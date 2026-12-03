@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -c "import flask,pymupdf,rapidocr_onnxruntime,fontTools" >nul 2>nul
if errorlevel 1 (
    echo 正在安装运行依赖，首次启动需要联网……
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo 安装失败。请检查 Python 和网络后重试。
        pause
        exit /b 1
    )
)
python app.py
if errorlevel 1 pause
