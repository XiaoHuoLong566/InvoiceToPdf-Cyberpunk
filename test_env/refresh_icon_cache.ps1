# ============================================================
#  refresh_icon_cache.ps1
#  一键强刷 Windows 图标缓存 (解决 EXE 换图标后仍显示旧空白)
#
#  使用:  以管理员身份运行 PowerShell, 然后:
#         powershell -ExecutionPolicy Bypass -File .\refresh_icon_cache.ps1
#
#  原理:  Windows 资源管理器在 %LOCALAPPDATA% 维护 IconCache.db 缩略图缓存.
#         重建 EXE 图标后, 必须杀掉 Explorer → 删缓存 → 重启 Explorer,
#         才能让资源管理器重新读取 .exe 内部的 RT_ICON 资源.
# ============================================================

# 0) 提升权限 (脚本自身未管理员时, 自动以管理员重启)
$currentPrincipal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $currentPrincipal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "[!] 需要管理员权限, 正在以管理员身份重新启动..." -ForegroundColor Yellow
    Start-Process powershell -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`"" -Verb RunAs
    exit
}

Write-Host "`n=== Windows 图标缓存强刷工具 ===" -ForegroundColor Cyan
Write-Host "[1/4] 关闭资源管理器 (Explorer.exe) ..." -ForegroundColor Green
$explorer = Get-Process -Name explorer -ErrorAction SilentlyContinue
if ($explorer) {
    Stop-Process -Name explorer -Force
    Start-Sleep -Seconds 1
    Write-Host "  OK  explorer 已结束 (PID 数: $($explorer.Count))" -ForegroundColor DarkGray
} else {
    Write-Host "  跳过 (explorer 未运行)" -ForegroundColor DarkGray
}

Write-Host "[2/4] 清除图标/缩略图缓存 ..." -ForegroundColor Green
$cachePaths = @(
    "$env:LOCALAPPDATA\IconCache.db",
    "$env:LOCALAPPDATA\Microsoft\Windows\Explorer\iconcache*",
    "$env:LOCALAPPDATA\Microsoft\Windows\Explorer\thumbcache_*.db",
    "$env:LOCALAPPDATA\Microsoft\Windows\Explorer\thumbcache_idx_*.db"
)
foreach ($p in $cachePaths) {
    $items = Get-Item $p -ErrorAction SilentlyContinue
    if ($items) {
        foreach ($it in $items) {
            try {
                Remove-Item $it.FullName -Force -ErrorAction Stop
                Write-Host "  OK  已删除: $($it.Name)" -ForegroundColor DarkGray
            } catch {
                Write-Host "  WARN 跳过 (文件占用): $($it.Name)" -ForegroundColor Yellow
            }
        }
    } else {
        Write-Host "  --  未发现: $p" -ForegroundColor DarkGray
    }
}

Write-Host "[3/4] 重建图标缓存数据库 (触发 SHChangeNotify) ..." -ForegroundColor Green
# 用 [Win32] 通知系统重建图标缓存
$signature = @"
[DllImport("shell32.dll", CharSet=CharSet.Auto)]
public static extern void SHChangeNotify(uint wEventId, uint uFlags, IntPtr dwItem1, IntPtr dwItem2);
"@
$type = Add-Type -MemberDefinition $signature -Name "SHChangeNotify" -Namespace "Win32" -PassThru
# 0x08000000 = SHCNE_ASSOCCHANGED, 0x0000 = SHCNF_IDLIST
$type::SHChangeNotify(0x08000000, 0x0000, [IntPtr]::Zero, [IntPtr]::Zero)
Write-Host "  OK  系统已通知图标变更" -ForegroundColor DarkGray

Write-Host "[4/4] 重启资源管理器 (Explorer.exe) ..." -ForegroundColor Green
Start-Process explorer
Start-Sleep -Seconds 2
$new = Get-Process -Name explorer -ErrorAction SilentlyContinue
if ($new) {
    Write-Host "  OK  explorer 已重启 (新 PID: $($new.Id))" -ForegroundColor DarkGray
} else {
    Write-Host "  WARN explorer 启动失败, 请手动启动" -ForegroundColor Yellow
}

Write-Host "`n=== 完成 ===" -ForegroundColor Cyan
Write-Host "现在请重新打开资源管理器, 查看 dist\InvoiceToPdf.exe" -ForegroundColor White
Write-Host "如仍显示旧图标, 请尝试:" -ForegroundColor White
Write-Host "  · 右键 EXE → 属性 → 更改图标 → 还原默认" -ForegroundColor White
Write-Host "  · 复制 EXE 到另一个目录, 看新位置是否显示新图标" -ForegroundColor White
