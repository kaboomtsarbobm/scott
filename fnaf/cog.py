from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

ROOT = Path(__file__).parent
EXPORT = ROOT / "assets" / "original_export"
RESOURCE = EXPORT / "resources"

# The supplied Clickteam project exposes these concepts by name:
# "bonie AI", "chica AI", "freddy AI", "foxy AI", "fox progress",
# "power left", "usage meter", "time of day", "minute counter",
# "ready to attack left/right", "control room view", "control room follow",
# "freddy got in", "power down", and the camera names.  The event sheet
# itself is serialized, so this file reconstructs the remaining behavior.
NIGHT_SECONDS = 535.0  # 8:55 real-time shift
AI_INTERVAL = 4.97
UI_INTERVAL = 5.0
DOOR_ATTACK_DELAY = 4.97
DOOR_RETREAT_DELAY = 5.0
FOXY_RUN_SECONDS = 3.0
POWER_OUT_GRACE = (7.0, 18.0)

CAMERAS: dict[str, dict[str, object]] = {
    "1A": {"name": "Show Stage", "base": "0002.png", "frames": {"Bonnie": "0019.png", "Chica": "0068.png", "Freddy": "0223.png"}},
    "1B": {"name": "Dining Area", "base": "0048.png", "frames": {"Bonnie": "0090.png", "Chica": "0215.png", "Freddy": "0120.png"}},
    "1C": {"name": "Pirate Cove", "base": "0066.png", "foxy": ("0066.png", "0211.png", "0240.png", "0338.png")},
    "2A": {"name": "West Hall", "base": "0043.png", "frames": {"Bonnie": "0244.png"}},
    "2B": {"name": "West Hall Corner", "base": "0241.png", "frames": {"Bonnie": ("0284.png", "0286.png", "0288.png", "0290.png")}},
    "3": {"name": "Supply Closet", "base": "0041.png", "frames": {"Bonnie": "0354.png"}},
    "4A": {"name": "East Hall", "base": "0044.png", "frames": {"Chica": "0484.png", "Freddy": "0486.png"}},
    "4B": {"name": "East Hall Corner", "base": "0083.png", "frames": {"Chica": "0493.png", "Freddy": "0485.png"}},
    "5": {"name": "Backstage", "base": "0494.png", "frames": {"Bonnie": "0478.png"}},
    "6": {"name": "Kitchen", "base": "0012.png", "audio_only": True},
    "7": {"name": "Restrooms", "base": "0217.png", "frames": {"Chica": "0220.png", "Freddy": "0219.png"}},
}

# Room graph recovered from the camera labels in the supplied project.
BONNIE_ROUTE = ("1A", "1B", "5", "3", "2A", "2B", "LEFT_DOOR")
CHICA_ROUTE = ("1A", "1B", "7", "6", "4A", "4B", "RIGHT_DOOR")
FREDDY_ROUTE = ("1A", "1B", "7", "6", "4A", "4B")

# Night tables use the familiar 0-20 AI scale. The source itself labels the
# bands as easy (0-2), medium (3-6), hard (7-12), and extreme (12+).
NIGHT_AI: dict[int, dict[str, int]] = {
    1: {"Bonnie": 3, "Chica": 1, "Freddy": 0, "Foxy": 1},
    2: {"Bonnie": 5, "Chica": 3, "Freddy": 1, "Foxy": 2},
    3: {"Bonnie": 7, "Chica": 5, "Freddy": 2, "Foxy": 4},
    4: {"Bonnie": 10, "Chica": 8, "Freddy": 5, "Foxy": 6},
    5: {"Bonnie": 12, "Chica": 10, "Freddy": 7, "Foxy": 8},
    6: {"Bonnie": 15, "Chica": 14, "Freddy": 12, "Foxy": 10},
}

JUMPSCARES = {
    "Bonnie": "0291.png",
    "Chica": "0228.png",
    "Freddy": "0442.png",
    "Foxy": "0440.png",
    "POWER": "0548.png",
    "Golden Freddy": "0555.png",
}

OFFICE_BASE = "0039.png"
OFFICE_BONNIE = "0478.png"
OFFICE_CHICA = "0493.png"
OFFICE_FREDDY = "0489.png"
OFFICE_FOXY = "0396.png"

AUDIO = {
    "run": "run",
    "pirate": "pirate song2",
    "powerdown": "powerdown",
    "door": "DOOR_POUNDING_ME_D0291401",
    "scream": "XSCREAM",
    "static": "static",
}


def now() -> float:
    return time.monotonic()


@dataclass
class Night:
    owner_id: int
    night: int = 1
    custom_ai: Optional[dict[str, int]] = None
    started: float = field(default_factory=now)
    last_ai: float = field(default_factory=now)
    last_power: float = field(default_factory=now)
    last_render: float = 0.0
    power: float = 99.0
    left_door: bool = False
    right_door: bool = False
    left_light: bool = False
    right_light: bool = False
    monitor: bool = False
    camera: str = "1A"
    positions: dict[str, int] = field(default_factory=lambda: {"Bonnie": 0, "Chica": 0, "Freddy": 0})
    door_arrival: dict[str, float] = field(default_factory=dict)
    door_checked_at: dict[str, float] = field(default_factory=dict)
    last_move: dict[str, float] = field(default_factory=dict)
    foxy_last_run: float = 0.0
    foxy_stage: int = 0
    foxy_run_at: float = 0.0
    foxy_hits: int = 0
    power_out_at: float = 0.0
    power_out_deadline: float = 0.0
    over: bool = False
    won: bool = False
    reason: str = ""
    attacker: str = ""
    cue: str = "The office fan hums quietly."
    last_freddy_room: str = "1A"
    golden_freddy: bool = False
    golden_freddy_chance: float = 0.0
    last_camera_before_lower: str = "1A"
    left_light_until: float = 0.0
    right_light_until: float = 0.0
    golden_freddy_triggered: bool = False
    last_cue_key: str = ""
    message: Optional[discord.Message] = None
    task: Optional[asyncio.Task] = None

    @property
    def elapsed(self) -> float:
        return max(0.0, now() - self.started)

    @property
    def hour(self) -> int:
        return min(6, int(self.elapsed / (NIGHT_SECONDS / 6)))

    @property
    def clock(self) -> str:
        return "12 AM" if self.hour == 0 else f"{self.hour} AM"

    @property
    def usage(self) -> int:
        return 1 + int(self.left_door) + int(self.right_door) + int(self.left_light) + int(self.right_light) + int(self.monitor)

    def ai_level(self, character: str) -> int:
        if self.custom_ai is not None:
            return max(0, min(20, self.custom_ai.get(character, 0)))
        # The original project stores a separate AI value for each character.
        # These per-night defaults are reconstructed estimates; Custom Night
        # values are supplied directly by the player on the original 0–20 scale.
        return NIGHT_AI[min(6, max(1, self.night))][character]

    def roll_ai(self, character: str) -> bool:
        level = self.ai_level(character)
        return level > 0 and random.randint(1, 20) <= level

    def finish(self, won: bool, reason: str, attacker: str = "") -> None:
        if self.over:
            return
        self.over, self.won = True, won
        self.reason, self.attacker = reason, attacker

    def current_room(self, character: str) -> str:
        route = {"Bonnie": BONNIE_ROUTE, "Chica": CHICA_ROUTE, "Freddy": FREDDY_ROUTE}[character]
        return route[self.positions[character]]

    def move_character(self, character: str) -> None:
        route = {"Bonnie": BONNIE_ROUTE, "Chica": CHICA_ROUTE, "Freddy": FREDDY_ROUTE}[character]
        pos = self.positions[character]
        if pos >= len(route) - 1:
            return
        self.positions[character] = pos + 1
        self.cue = {
            "Bonnie": "A faint movement comes from the west side.",
            "Chica": "A distant metallic sound comes from the east side.",
            "Freddy": "Something heavy moved somewhere in the building.",
        }[character]
        room = route[self.positions[character]]
        if room in ("LEFT_DOOR", "RIGHT_DOOR"):
            self.door_arrival[character] = now()

    def retreat(self, character: str) -> None:
        self.positions[character] = max(0, self.positions[character] - 1)
        self.door_arrival.pop(character, None)

    def drain_power(self, stamp: float) -> None:
        if self.left_light and stamp >= self.left_light_until:
            self.left_light = False
        if self.right_light and stamp >= self.right_light_until:
            self.right_light = False
        dt = min(8.0, max(0.0, stamp - self.last_power))
        self.last_power = stamp
        # FNAF's usage meter is additive: each active bar increases the drain.
        # One bar is approximately 0.11 percentage points/second; additional
        # bars add approximately the same amount. This is an approximation of
        # the serialized project's power-left/per-second event logic.
        drain_per_second = 0.11 * max(1, self.usage)
        self.power = max(0.0, self.power - drain_per_second * dt)
        if self.power <= 0 and not self.power_out_at and not self.over:
            self.left_door = self.right_door = False
            self.left_light = self.right_light = self.monitor = False
            self.power_out_at = stamp
            self.power_out_deadline = stamp + random.uniform(*POWER_OUT_GRACE)
            self.cue = "POWER OUT. The office falls silent."

    def _move_to(self, character: str, next_position: int) -> None:
        route = {"Bonnie": BONNIE_ROUTE, "Chica": CHICA_ROUTE, "Freddy": FREDDY_ROUTE}[character]
        self.positions[character] = max(0, min(len(route) - 1, next_position))
        room = route[self.positions[character]]
        self.last_move[character] = now()
        if room in ("LEFT_DOOR", "RIGHT_DOOR"):
            self.door_arrival[character] = now()
            self.door_checked_at[character] = now()
        self.cue = {
            "Bonnie": "A faint movement comes from the west side.",
            "Chica": "A metallic movement echoes from the east side.",
            "Freddy": "A heavy movement can be heard somewhere in the restaurant.",
        }[character]

    def _advance_route(self, character: str) -> None:
        route = {"Bonnie": BONNIE_ROUTE, "Chica": CHICA_ROUTE, "Freddy": FREDDY_ROUTE}[character]
        pos = self.positions[character]
        if pos < len(route) - 1:
            self._move_to(character, pos + 1)

    def _at_door(self, character: str) -> bool:
        room = self.current_room(character)
        return room in ("LEFT_DOOR", "RIGHT_DOOR")

    def move_bonnie(self) -> None:
        if self._at_door("Bonnie") or not self.roll_ai("Bonnie"):
            return
        room = self.current_room("Bonnie")
        if room == "1B":
            # The backstage/closet branch is the west-side route. The other
            # branch proceeds through the west hall and its corner.
            if random.random() < 0.55:
                self._move_to("Bonnie", 2)  # Backstage
            else:
                self._move_to("Bonnie", 4)  # West Hall
            return
        self._advance_route("Bonnie")

    def move_chica(self) -> None:
        if self._at_door("Chica") or not self.roll_ai("Chica"):
            return
        self._advance_route("Chica")

    def move_freddy(self) -> None:
        room = self.current_room("Freddy")
        # Freddy's east-corner state is special: watching his camera holds him,
        # while lowering the monitor with the right door open gives him a move.
        if self.monitor and self.camera == room:
            return
        if not self.roll_ai("Freddy"):
            return
        if room == "4B":
            if self.right_door:
                self.cue = "Freddy is waiting at the East Hall Corner."
                return
            if not self.monitor:
                self.finish(False, "Freddy entered the office from the East Hall Corner.", "Freddy")
            return
        self._advance_route("Freddy")

    def move_foxy(self, stamp: float) -> None:
        if self.foxy_run_at:
            return
        # Foxy is more likely to progress when the player neglects Pirate Cove.
        # The original project exposes a separate fox-progress/activity pair.
        if self.foxy_stage < 3 and self.roll_ai("Foxy"):
            watching_cove = self.monitor and self.camera == "1C"
            if not watching_cove:
                self.foxy_stage = min(3, self.foxy_stage + 1)
                self.cue = ("The Pirate Cove curtains have shifted.",
                            "Foxy is leaning out of the curtains.",
                            "Foxy has left Pirate Cove.")[min(2, self.foxy_stage - 1)]
        if self.foxy_stage >= 3:
            self.foxy_run_at = stamp + FOXY_RUN_SECONDS
            self.cue = "FOOTSTEPS! Foxy is sprinting down the West Hall!"

    def resolve_doors(self, stamp: float) -> None:
        for character, side in (("Bonnie", "left"), ("Chica", "right")):
            door_room = "LEFT_DOOR" if side == "left" else "RIGHT_DOOR"
            if self.current_room(character) != door_room:
                continue
            closed = self.left_door if side == "left" else self.right_door
            arrived = self.door_arrival.setdefault(character, stamp)
            if not closed and stamp - arrived >= DOOR_ATTACK_DELAY:
                self.finish(False, f"{character} entered through the open {side} doorway.", character)
                return
            if closed and stamp - arrived >= DOOR_RETREAT_DELAY:
                self.retreat(character)
                self.cue = f"{character} moved away from the {side} door."

        if self.current_room("Freddy") == "4B":
            if self.right_door:
                self.cue = "Freddy is waiting at the East Hall Corner."
            elif not self.monitor:
                self.finish(False, "Freddy entered the office from the East Hall Corner.", "Freddy")

    def resolve_foxy(self, stamp: float) -> None:
        if not self.foxy_run_at or stamp < self.foxy_run_at:
            return
        self.foxy_run_at = 0.0
        self.foxy_stage = 0
        self.foxy_last_run = stamp
        if self.left_door:
            damage = min(10.0, 5.0 + self.foxy_hits * 1.5)
            self.foxy_hits += 1
            self.power = max(0.0, self.power - damage)
            self.cue = f"BANG! Foxy struck the left door. {damage:.1f}% power lost."
        else:
            self.finish(False, "Foxy sprinted through the open left doorway.", "Foxy")

    def maybe_golden_freddy(self) -> None:
        if self.golden_freddy_triggered or not self.monitor or self.camera != "2B":
            return
        if random.random() < 0.002:
            self.golden_freddy_triggered = True
            self.cue = "The East Hall Corner image flickers into an unfamiliar yellow face."

    def tick_ai(self, stamp: float) -> None:
        if self.over:
            return
        if self.power_out_at:
            if stamp >= self.power_out_deadline:
                self.finish(False, "The power ran out. The office went silent.", "POWER")
            return
        self.move_bonnie()
        self.move_chica()
        self.move_freddy()
        self.move_foxy(stamp)
        self.resolve_doors(stamp)
        self.resolve_foxy(stamp)
        self.maybe_golden_freddy()
        if self.elapsed >= NIGHT_SECONDS and not self.over:
            self.finish(True, "6 AM — you survived the night!")


class CustomNightView(discord.ui.View):
    def __init__(self, cog: "FNAFCog", owner_id: int):
        super().__init__(timeout=600)
        self.cog = cog
        self.owner_id = owner_id
        self.values = {"Bonnie": 10, "Chica": 10, "Freddy": 10, "Foxy": 10}
        self.build()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("This custom night belongs to someone else.", ephemeral=True)
            return False
        return True

    def build(self) -> None:
        self.clear_items()
        for name in ("Bonnie", "Chica", "Freddy", "Foxy"):
            select = discord.ui.Select(
                placeholder=f"{name}: AI {self.values[name]}",
                options=[discord.SelectOption(label=f"AI {i}", value=f"{name}:{i}", default=(i == self.values[name])) for i in range(21)],
                row=(0 if name == "Bonnie" else 1 if name == "Chica" else 2 if name == "Freddy" else 3),
            )
            async def callback(interaction: discord.Interaction, select=select):
                value = select.values[0]
                name, number = value.split(":")
                self.values[name] = int(number)
                self.build()
                await interaction.response.edit_message(embed=self.embed(), view=self)
            select.callback = callback
            self.add_item(select)
        start = discord.ui.Button(label="Start Custom Night", style=discord.ButtonStyle.success, row=4, emoji="▶️")
        start.callback = self.start
        self.add_item(start)
        back = discord.ui.Button(label="Back", style=discord.ButtonStyle.secondary, row=4)
        back.callback = self.back
        self.add_item(back)

    def embed(self) -> discord.Embed:
        text = "\n".join(f"**{k}:** AI {v}" for k, v in self.values.items())
        return discord.Embed(title="7TH NIGHT — CUSTOM NIGHT", description=text + "\n\nChoose each AI level from 0–20.", color=0x222222)

    async def start(self, interaction: discord.Interaction) -> None:
        await self.cog.stop_session(self.owner_id)
        n = Night(self.owner_id, night=6, custom_ai=dict(self.values))
        self.cog.sessions[self.owner_id] = n
        view = FNAFView(self.cog, self.owner_id, n, "office")
        await interaction.response.edit_message(embed=self.cog.embed(n, "office"), view=view, attachments=[discord.File(self.cog.image_for(n, "office"), filename="fnaf-screen.png")])
        n.message = await interaction.original_response()
        n.task = asyncio.create_task(self.cog.run_night(n, view))

    async def back(self, interaction: discord.Interaction) -> None:
        view = FNAFView(self.cog, self.owner_id)
        await interaction.response.edit_message(embed=self.cog.menu_embed(), view=view, attachments=[discord.File(self.cog.menu_image, filename="fnaf-screen.png")])


class FNAFView(discord.ui.View):
    def __init__(self, cog: "FNAFCog", owner_id: int, night: Optional[Night] = None, screen: str = "menu"):
        super().__init__(timeout=3600)
        self.cog, self.owner_id, self.night, self.screen = cog, owner_id, night, screen
        self.build()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("This FNAF session belongs to someone else.", ephemeral=True)
            return False
        return True

    def button(self, label, style, callback, row=0, emoji=None, disabled=False):
        item = discord.ui.Button(label=label, style=style, row=row, emoji=emoji, disabled=disabled)
        item.callback = callback
        self.add_item(item)

    def build(self):
        self.clear_items()
        n = self.night
        if self.screen == "menu" or n is None:
            self.button("New Game", discord.ButtonStyle.success, self.start_game, emoji="▶️")
            self.button("6th Night", discord.ButtonStyle.primary, self.start_sixth, emoji="6️⃣")
            self.button("7th Night / Custom", discord.ButtonStyle.primary, self.custom_night, emoji="⚙️")
            self.button("How to Play", discord.ButtonStyle.secondary, self.how_to, emoji="📖")
            return
        if n.over:
            self.button("Main Menu", discord.ButtonStyle.secondary, self.main_menu)
            if n.won and n.night < 6 and n.custom_ai is None:
                self.button("Next Night", discord.ButtonStyle.success, self.next_night, emoji="➡️")
            return
        if self.screen == "camera":
            for i, key in enumerate(CAMERAS):
                style = discord.ButtonStyle.success if n.camera == key else discord.ButtonStyle.secondary
                self.button(f"CAM {key}", style, self.select_camera(key), row=i // 4)
            self.button("Lower Monitor", discord.ButtonStyle.danger, self.lower_monitor, row=3, emoji="⬇️")
            return
        self.button("Left Light", discord.ButtonStyle.primary if n.left_light else discord.ButtonStyle.secondary, self.toggle_left_light, emoji="💡")
        self.button("Left Door", discord.ButtonStyle.danger if n.left_door else discord.ButtonStyle.secondary, self.toggle_left_door, emoji="🚪")
        self.button("Cameras", discord.ButtonStyle.success, self.raise_monitor, emoji="📹")
        self.button("Right Door", discord.ButtonStyle.danger if n.right_door else discord.ButtonStyle.secondary, self.toggle_right_door, emoji="🚪")
        self.button("Right Light", discord.ButtonStyle.primary if n.right_light else discord.ButtonStyle.secondary, self.toggle_right_light, emoji="💡")
        self.button("Main Menu", discord.ButtonStyle.secondary, self.main_menu, row=1)

    async def redraw(self, interaction):
        self.build()
        await interaction.response.edit_message(embed=self.cog.embed(self.night, self.screen), view=self, attachments=[discord.File(self.cog.image_for(self.night, self.screen), filename="fnaf-screen.png")])

    async def start_game(self, interaction):
        await self.cog.start_night_from_interaction(interaction, 1)

    async def start_sixth(self, interaction):
        await self.cog.start_night_from_interaction(interaction, 6)

    async def custom_night(self, interaction):
        custom = CustomNightView(self.cog, self.owner_id)
        await interaction.response.edit_message(embed=custom.embed(), view=custom)

    async def how_to(self, interaction):
        embed = discord.Embed(title="HOW TO PLAY", description=(
            "Survive from **12 AM to 6 AM**. A full shift lasts **8:55**.\n\n"
            "• Watch the cameras and track movement.\n"
            "• Use the hallway lights only when needed.\n"
            "• Shut the matching door when an animatronic reaches it.\n"
            "• Foxy can run from Pirate Cove down the West Hall.\n"
            "• Every active system increases the usage meter and power drain.\n"
            "• CAM 6 / Kitchen is audio-only in the source export.\n"
            "• Survive Nights 1–5, then tackle the 6th Night. Custom Night uses individual 0–20 AI settings."
        ), color=0x222222)
        embed.set_image(url="attachment://fnaf-screen.png")
        await interaction.response.edit_message(embed=embed, view=FNAFView(self.cog, self.owner_id), attachments=[discord.File(self.cog.menu_image, filename="fnaf-screen.png")])

    async def raise_monitor(self, interaction):
        self.night.monitor, self.screen = True, "camera"
        await self.redraw(interaction)

    async def lower_monitor(self, interaction):
        self.night.last_camera_before_lower = self.night.camera
        self.night.monitor, self.screen = False, "office"
        if self.night.golden_freddy_triggered and not self.night.over:
            self.night.golden_freddy = True
            self.night.finish(False, "A strange yellow figure appeared in the office.", "Golden Freddy")
        await self.redraw(interaction)

    def select_camera(self, key):
        async def callback(interaction):
            self.night.camera = key
            await self.redraw(interaction)
        return callback

    async def toggle_left_door(self, interaction):
        self.night.left_door = not self.night.left_door
        await self.redraw(interaction)

    async def toggle_right_door(self, interaction):
        self.night.right_door = not self.night.right_door
        await self.redraw(interaction)

    async def toggle_left_light(self, interaction):
        stamp = now()
        self.night.left_light = True
        self.night.left_light_until = stamp + 1.35
        await self.redraw(interaction)

    async def toggle_right_light(self, interaction):
        stamp = now()
        self.night.right_light = True
        self.night.right_light_until = stamp + 1.35
        await self.redraw(interaction)

    async def main_menu(self, interaction):
        await self.cog.stop_session(self.owner_id)
        self.night, self.screen = None, "menu"
        self.build()
        await interaction.response.edit_message(embed=self.cog.menu_embed(), view=self, attachments=[discord.File(self.cog.menu_image, filename="fnaf-screen.png")])

    async def next_night(self, interaction):
        await self.cog.start_night_from_interaction(interaction, min(6, self.night.night + 1))


class FNAFCog(commands.Cog):
    fnaf = app_commands.Group(name="fnaf", description="Five Nights at Freddy's")

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.sessions: dict[int, Night] = {}
        self.menu_image = self.asset("0000.png")

    def asset(self, filename: str) -> Path:
        path = RESOURCE / filename
        return path if path.exists() else RESOURCE / "0039.png"

    def menu_embed(self):
        embed = discord.Embed(title="FIVE NIGHTS AT FREDDY'S", description=(
            "**FREDDY FAZBEAR'S PIZZA**\n\n"
            "Watch the cameras. Manage the doors. Conserve your power.\n\n"
            "**12:00 AM — Night 1**"
        ), color=0x202020)
        embed.set_image(url="attachment://fnaf-screen.png")
        embed.set_footer(text="FNAF 1 — reconstructed from supplied HTML5 export • v10")
        return embed

    def camera_image(self, n: Night) -> str:
        camera = CAMERAS[n.camera]
        if n.camera == "1C":
            frames = camera["foxy"]
            return frames[min(3, n.foxy_stage)]
        if camera.get("audio_only"):
            return str(camera["base"])
        # Prefer the exported still for the exact character/camera pair. The
        # resource set contains several animation frames; where a sequence is
        # known, select a stable frame instead of fabricating a composite.
        filename = str(camera["base"])
        for character in ("Bonnie", "Chica", "Freddy"):
            if n.current_room(character) != n.camera:
                continue
            frame = camera.get("frames", {}).get(character)
            if isinstance(frame, tuple):
                filename = frame[(int(n.elapsed / 1.2) % len(frame))]
            elif isinstance(frame, str):
                filename = frame
        return filename

    def image_for(self, n: Optional[Night], screen: str) -> Path:
        if n is None or screen == "menu":
            return self.menu_image
        if n.over:
            return self.asset(JUMPSCARES.get(n.attacker, "0548.png"))
        if n.power_out_at:
            return self.asset(JUMPSCARES["POWER"])
        if screen == "camera":
            return self.asset(self.camera_image(n))
        if n.left_light:
            if n.current_room("Bonnie") == "LEFT_DOOR":
                return self.asset(OFFICE_BONNIE)
            if n.foxy_run_at:
                return self.asset(OFFICE_FOXY)
        if n.right_light:
            if n.current_room("Chica") == "RIGHT_DOOR":
                return self.asset(OFFICE_CHICA)
            if n.current_room("Freddy") == "RIGHT_DOOR":
                return self.asset(OFFICE_FREDDY)
        return self.asset(OFFICE_BASE)

    def embed(self, n: Night, screen: str):
        if n.over:
            title = "6 AM — NIGHT COMPLETE" if n.won else "GAME OVER"
            embed = discord.Embed(title=title, description=n.reason, color=discord.Color.green() if n.won else discord.Color.red())
            embed.add_field(name="NIGHT", value="7TH / CUSTOM" if n.custom_ai is not None else str(n.night), inline=True)
            embed.add_field(name="FINAL POWER", value=f"{n.power:.0f}%", inline=True)
            embed.set_image(url="attachment://fnaf-screen.png")
            return embed
        if n.power_out_at:
            desc = "The office is dark. The systems have shut down."
            embed = discord.Embed(title="POWER OUT", description=desc, color=0x111111)
        elif screen == "camera":
            camera = CAMERAS[n.camera]
            present = []
            for character in ("Bonnie", "Chica", "Freddy"):
                if n.current_room(character) == n.camera:
                    present.append(character)
            if n.camera == "1C":
                present.append(("Curtains closed", "Foxy peeking out", "Foxy is watching", "PIRATE COVE IS EMPTY")[n.foxy_stage])
            if camera.get("audio_only"):
                desc = "**CAM 6 — KITCHEN**\n*Audio-only feed. You can hear movement, but the camera provides no picture.*"
            else:
                desc = "\n".join(f"• {x}" for x in present) if present else "*No movement detected.*"
            embed = discord.Embed(title=f"CAM {n.camera} — {str(camera['name']).upper()}", description=desc, color=0x222222)
        else:
            left = "🔴 CLOSED" if n.left_door else ("🟡 LIGHT ON" if n.left_light else "⚫ OPEN")
            right = "🔴 CLOSED" if n.right_door else ("🟡 LIGHT ON" if n.right_light else "⚫ OPEN")
            embed = discord.Embed(title="SECURITY OFFICE", description=f"*{n.cue}*", color=0x222222)
            embed.add_field(name="LEFT", value=left, inline=True)
            embed.add_field(name="RIGHT", value=right, inline=True)
            if n.left_light:
                embed.add_field(name="WEST HALL", value="⚠️ Bonnie/Foxy activity detected." if n.current_room("Bonnie") == "LEFT_DOOR" or n.foxy_run_at else "No one visible.", inline=False)
            if n.right_light:
                threats = [x for x in ("Chica", "Freddy") if n.current_room(x) == "RIGHT_DOOR"]
                embed.add_field(name="EAST HALL", value=("⚠️ " + ", ".join(threats) + " at the doorway." if threats else "No one visible."), inline=False)
        embed.set_image(url="attachment://fnaf-screen.png")
        embed.add_field(name="TIME", value=n.clock, inline=True)
        embed.add_field(name="POWER", value=f"{n.power:.0f}%", inline=True)
        usage_bars = min(6, n.usage)
        embed.add_field(name="USAGE", value="▰" * usage_bars + "▱" * (6 - usage_bars), inline=True)
        mode = "7TH NIGHT / CUSTOM" if n.custom_ai is not None else f"NIGHT {n.night}"
        embed.set_footer(text=f"{mode} • 12 AM–6 AM • 8:55 shift")
        return embed

    async def start_night_from_interaction(self, interaction: discord.Interaction, number: int):
        await self.stop_session(interaction.user.id)
        n = Night(interaction.user.id, night=number)
        self.sessions[interaction.user.id] = n
        view = FNAFView(self, interaction.user.id, n, "office")
        await interaction.response.edit_message(embed=self.embed(n, "office"), view=view, attachments=[discord.File(self.image_for(n, "office"), filename="fnaf-screen.png")])
        n.message = await interaction.original_response()
        n.task = asyncio.create_task(self.run_night(n, view))

    async def run_night(self, n: Night, view: FNAFView):
        try:
            while not n.over and self.sessions.get(n.owner_id) is n:
                await asyncio.sleep(0.25)
                stamp = now()
                n.drain_power(stamp)
                if stamp - n.last_ai >= AI_INTERVAL:
                    n.last_ai = stamp
                    n.tick_ai(stamp)
                if n.elapsed >= NIGHT_SECONDS and not n.over:
                    n.finish(True, "6 AM — you survived the night!")
                if n.message and (stamp - n.last_render >= UI_INTERVAL or n.over):
                    n.last_render = stamp
                    view.build()
                    try:
                        await n.message.edit(embed=self.embed(n, view.screen), view=view, attachments=[discord.File(self.image_for(n, view.screen), filename="fnaf-screen.png")])
                    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                        break
                if n.over:
                    break
        except asyncio.CancelledError:
            pass

    async def stop_session(self, user_id: int):
        previous = self.sessions.pop(user_id, None)
        if previous and previous.task and previous.task is not asyncio.current_task():
            previous.task.cancel()

    @fnaf.command(name="start", description="Open the FNAF 1 main menu")
    async def start(self, interaction: discord.Interaction):
        view = FNAFView(self, interaction.user.id)
        await interaction.response.send_message(embed=self.menu_embed(), view=view, file=discord.File(self.menu_image, filename="fnaf-screen.png"), ephemeral=True)

    @fnaf.command(name="stop", description="Stop your current FNAF night")
    async def stop(self, interaction: discord.Interaction):
        await self.stop_session(interaction.user.id)
        await interaction.response.send_message("Your FNAF session has been stopped.", ephemeral=True)

    async def cog_load(self):
        self.bot.tree.add_command(self.fnaf)

    async def cog_unload(self):
        for user_id in list(self.sessions):
            await self.stop_session(user_id)
        self.bot.tree.remove_command(self.fnaf.name, type=self.fnaf.type)
