# 一键构建并推送镜像到 Docker Hub（Windows PowerShell，需要本机已安装 Docker Desktop）
# 用法：
#   .\scripts\build-push.ps1 -DockerHubUser 你的DockerHub用户名
# 首次会提示 docker login（密码填 Docker Hub 的 Access Token，不是网页登录密码）
param(
  [Parameter(Mandatory = $true)][string]$DockerHubUser,
  [string]$Tag = "latest",
  [string]$Image = "shenmou-archive"
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
  docker login
  if ($LASTEXITCODE -ne 0) { throw "docker login 失败" }
  $imageRef = "$DockerHubUser/${Image}:$Tag"
  docker buildx build --platform linux/amd64 -t $imageRef --push .
  if ($LASTEXITCODE -ne 0) { throw "构建/推送失败" }
  Write-Host ""
  Write-Host "已推送到 Docker Hub: $imageRef"
  Write-Host "在 NAS 上执行: docker pull $imageRef"
} finally {
  Pop-Location
}
