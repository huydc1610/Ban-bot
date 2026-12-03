import discord
from discord import app_commands
from discord.ext import commands
import asyncio
import os
import sys
import time
import traceback
from dotenv import load_dotenv

import importlib
import config

for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

load_dotenv()

CONFIG_RELOAD_INTERVAL_SECONDS = float(os.getenv("CONFIG_RELOAD_INTERVAL_SECONDS", "2"))


def get_config_mtime() -> float:
    env_m = os.path.getmtime(".env") if os.path.exists(".env") else 0.0
    cfg_m = os.path.getmtime("config.py") if os.path.exists("config.py") else 0.0
    return max(env_m, cfg_m)


last_mtime = get_config_mtime()
last_config_check = 0.0
commands_synced = False
loaded_cog_names: set[str] = set()
guild_synced_count = 0
startup_state = {
    "ready": False,
    "steps": {
        "cogs_load": {"config_key": None, "status": "pending"},
        "global_commands": {"config_key": None, "status": "pending"},
        "guild_commands": {"config_key": None, "status": "pending"},
    },
}

intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)


async def auto_reload_config(interaction: discord.Interaction):
    global last_mtime, last_config_check
    now = time.monotonic()
    if now - last_config_check < CONFIG_RELOAD_INTERVAL_SECONDS:
        return True
    last_config_check = now

    try:
        current_mtime = get_config_mtime()
        if current_mtime > last_mtime:
            load_dotenv(override=True)
            importlib.reload(config)
            last_mtime = current_mtime
            print("Đã tự động tải lại config.py và .env (hot reload).")
    except Exception as e:
        print(f"Lỗi khi auto-reload config: {e}")
    return True


bot.tree.interaction_check = auto_reload_config


@bot.tree.error
async def on_app_command_error(
    interaction: discord.Interaction, error: app_commands.AppCommandError
):
    print("Unhandled app command error:")
    traceback.print_exception(type(error), error, error.__traceback__)
    message = "Lệnh bị lỗi khi xử lý. Kiểm tra log bot để xem chi tiết."
    try:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
    except Exception:
        traceback.print_exc()

INITIAL_COGS = [
    "cogs.radao",
    "cogs.nhapkho",
    "cogs.autoban",
    "cogs.autokick",
    "cogs.automessage",
    "cogs.emoji",
    "cogs.sticker",
    "cogs.checkonline",
]


async def load_cogs():
    step = startup_state["steps"]["cogs_load"]
    target_cogs = tuple(INITIAL_COGS)
    if step["status"] == "succeeded" and step["config_key"] == target_cogs:
        return

    failed_count = 0
    for cog in target_cogs:
        if cog in loaded_cog_names:
            continue
        try:
            await bot.load_extension(cog)
            loaded_cog_names.add(cog)
        except Exception as e:
            failed_count += 1
            print(f"[Startup] cogs_load error target={cog}: {e}")

    step["config_key"] = target_cogs
    step["status"] = "failed" if failed_count else "succeeded"
    startup_state["ready"] = all(
        s["status"] == "succeeded" for s in startup_state["steps"].values()
    )
    if failed_count == 0:
        print(f"[Startup] cogs_load: loaded={len(loaded_cog_names)}/{len(target_cogs)}")


@bot.event
async def on_ready():
    global commands_synced, guild_synced_count
    global_step = startup_state["steps"]["global_commands"]
    guild_step = startup_state["steps"]["guild_commands"]
    cogs_step = startup_state["steps"]["cogs_load"]

    was_ready = startup_state["ready"]
    clear_global = os.getenv("CLEAR_GLOBAL_COMMANDS_ON_STARTUP", "1") == "1"
    guild_id = getattr(config.MAIN_GUILD_ID, "id", config.MAIN_GUILD_ID)

    global_needs_run = (
        global_step["status"] != "succeeded"
        or global_step["config_key"] != clear_global
    )
    guild_needs_run = (
        guild_step["status"] != "succeeded"
        or guild_step["config_key"] != guild_id
    )

    if global_needs_run:
        try:
            if clear_global:
                bot.tree.clear_commands(guild=None)
                await bot.tree.sync(guild=None)
            global_step["config_key"] = clear_global
            global_step["status"] = "succeeded"
        except Exception as e:
            global_step["config_key"] = clear_global
            global_step["status"] = "failed"
            print(f"[Startup] global_commands error: {e}")

    if guild_needs_run:
        try:
            synced = await bot.tree.sync(guild=config.MAIN_GUILD_ID)
            guild_synced_count = len(synced)
            guild_step["config_key"] = guild_id
            guild_step["status"] = "succeeded"
        except Exception as e:
            guild_step["config_key"] = guild_id
            guild_step["status"] = "failed"
            print(f"[Startup] guild_commands error target={guild_id}: {e}")

    commands_synced = (
        global_step["status"] == "succeeded"
        and guild_step["status"] == "succeeded"
    )
    startup_state["ready"] = (
        cogs_step["status"] == "succeeded" and commands_synced
    )

    if startup_state["ready"] and (not was_ready or global_needs_run or guild_needs_run):
        print(
            f"[Startup] ready: user={bot.user} ({bot.user.id}) "
            f"cogs={len(loaded_cog_names)}/{len(INITIAL_COGS)} "
            f"global_cleared={clear_global} guild={guild_id} synced={guild_synced_count}"
        )


async def main():
    async with bot:
        await load_cogs()
        token = os.getenv("TOKEN") or os.getenv("DISCORD_TOKEN")
        if not token:
            raise SystemExit("Missing bot token in environment (TOKEN or DISCORD_TOKEN)")
        await bot.start(token)


if __name__ == "__main__":
    asyncio.run(main())
