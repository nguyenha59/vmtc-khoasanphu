@echo off
chcp 65001 >nul
rem Chạy app cho máy khác trong cùng Wi-Fi / LAN truy cập (chỉ demo nội bộ, HTTP).
cd /d "%~dp0.."
if exist ".venv\Scripts\python.exe" (set PY=.venv\Scripts\python.exe) else (set PY=python)
rem Demo LAN = HTTP, tài khoản demo → CHỈ với dữ liệu giả. Cờ riêng APP_DEMO_LAN=1 (không dùng SYNTHETIC_DATA_ONLY:
rem cờ đó còn mở đường gửi dữ liệu sang OpenAI – bật nó chỉ để chạy demo là vô tình mở luôn đường đó).
findstr /r /c:"^APP_DEMO_LAN=1" .env >nul 2>&1
if errorlevel 1 (
  echo [DUNG] .env chua co APP_DEMO_LAN=1 - demo LAN chi dung voi du lieu GIA, may khong co du lieu that.
  echo Du lieu that: chay theo muc "Trien khai that" trong README ^(HTTPS, APP_ENV=production, doi mat khau^).
  pause
  exit /b 1
)
findstr /r /c:"^APP_ENV=production" .env >nul 2>&1
if not errorlevel 1 (
  echo [DUNG] APP_ENV=production - khong chay demo LAN HTTP tren may production.
  pause
  exit /b 1
)
echo CANH BAO: HTTP khong ma hoa, tai khoan demo. Chi dung Wi-Fi tin cay, tat app ngay sau demo.
echo.
echo Dia chi tren dien thoai (cung Wi-Fi):
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4"') do for /f "tokens=*" %%b in ("%%a") do echo    http://%%b:8000
echo (Bo qua dia chi 192.168.56.x - do la card mang ao VirtualBox)
echo Tat app: bam Ctrl+C trong cua so nay.
echo.
%PY% -m uvicorn api.main:app --host 0.0.0.0 --port 8000
pause
