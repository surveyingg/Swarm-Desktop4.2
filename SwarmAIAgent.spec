# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules, collect_data_files

hidden = [
    "hub_client",
    "llm_router",
    "connectors",
    "task_router",
    "smart_exec",
    "web_research",
    "skill_loader",
    "github_researcher",
    "jan_ram_guard",
    "workflow_observer",
    "evolution_engine",
    "project_manager",
    "voice_engine",
    "win_tools",
    "agent_core",
    "runtime_manager",
    "desktop_server",
    "pystray._win32",
    "PIL._tkinter_finder",
    "cv2",
    "mss",
    "pyautogui",
    "psutil",
    "sounddevice",
    "numpy",
]
hidden += collect_submodules("webview")

datas = [
    ("web", "web"),
    ("skills", "skills"),
    ("assets", "assets"),
    ("config.example.json", "."),
]
datas += collect_data_files("webview")

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SwarmAIAgent",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon="assets/app_icon.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="SwarmAIAgent",
)
