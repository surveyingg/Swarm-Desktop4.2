@echo off
chcp 65001 >nul
echo ====================================================
echo  Building Swarm AI Agent Windows Installer (v4.2)
echo ====================================================
python -m pip install --upgrade pip
pip install -r requirements.txt pyinstaller
pyinstaller SwarmAIAgent.spec --noconfirm --clean
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" (
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\SwarmAgentSetup.iss
    echo Done! Installer created in dist_installer\SwarmAgent_Setup_v4.2.exe
) else (
    echo PyInstaller bundle ready in dist\SwarmAIAgent\SwarmAIAgent.exe
    echo Install Inno Setup 6 to also create dist_installer\SwarmAgent_Setup_v4.2.exe
)
pause
