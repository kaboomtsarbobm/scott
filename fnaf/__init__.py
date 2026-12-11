from .cog import FNAFCog

async def setup(bot):
    await bot.add_cog(FNAFCog(bot))
