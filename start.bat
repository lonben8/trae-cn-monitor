@echo off
chcp 65001 >nul
title Trae CN 状态监控

echo ==============================================
echo   Trae CN 状态监控 - 一键启动
echo ==============================================
echo.

:: 检查 Python
where py >nul 2>nul
if %errorlevel% neq 0 (
    echo [错误] 未找到 Python，请先安装 Python 3.8+
    pause
    exit /b 1
)

:: 安装依赖
echo [1/4] 检查依赖...
py -m pip install pycryptodome -q
if %errorlevel% neq 0 (
    echo [警告] pycryptodome 安装失败，部分功能不可用
)

:: 提取密钥
echo [2/4] 提取数据库密钥...
if not exist key.json (
    py extract_key.py
    if %errorlevel% neq 0 (
        echo [警告] 密钥提取失败，尝试使用内置默认密钥
    )
) else (
    echo   key.json 已存在，跳过
)

:: 启动服务器
echo [3/4] 启动状态服务器...
start "Trae Monitor" py -u trae-monitor.py --port 8321

:: 等待服务器就绪
echo   等待服务器启动...
timeout /t 3 /nobreak >nul

:: 打开网页
echo [4/4] 打开网页仪表盘...
start http://localhost:8321/dashboard

echo.
echo ==============================================
echo   服务器已启动！
echo   网页: http://localhost:8321/dashboard
echo   JSON: http://localhost:8321/status
echo   统计: http://localhost:8321/stats
echo ==============================================
echo.
echo   按任意键关闭服务器...
pause >nul

:: 停止服务器
echo   正在关闭...
taskkill /f /fi "WINDOWTITLE eq Trae Monitor" >nul 2>nul
echo   已停止。
timeout /t 2 /nobreak >nul
