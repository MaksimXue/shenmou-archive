#!/usr/bin/env bash
# 一键构建并推送镜像到 Docker Hub（Linux / macOS / NAS SSH，需要 docker + buildx）
# 用法：
#   ./scripts/build-push.sh 你的DockerHub用户名 [tag]
# 或先 export DOCKERHUB_USER=xxx 再运行
set -euo pipefail
USER_NAME="${1:-${DOCKERHUB_USER:-}}"
TAG="${2:-latest}"
IMAGE_NAME="${IMAGE_NAME:-shenmou-archive}"
if [ -z "$USER_NAME" ]; then
  echo "用法: $0 <DockerHub用户名> [tag]" >&2
  exit 1
fi
cd "$(dirname "$0")/.."
docker login
IMAGE_REF="$USER_NAME/$IMAGE_NAME:$TAG"
docker buildx build --platform linux/amd64 -t "$IMAGE_REF" --push .
echo ""
echo "已推送到 Docker Hub: $IMAGE_REF"
echo "在 NAS 上执行: docker pull $IMAGE_REF"
