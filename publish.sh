#!/usr/bin/env bash
# 一键推送到 GitHub
# 用法: ./publish.sh 你的GitHub用户名  [仓库名]
# 例如: ./publish.sh zhangsan paper-download

set -euo pipefail

USERNAME="${1:-}"
REPO="${2:-paper-download}"

if [[ -z "$USERNAME" ]]; then
    echo "❌ 用法: ./publish.sh 你的GitHub用户名  [仓库名]"
    echo "   例如: ./publish.sh zhangsan paper-download"
    exit 1
fi

echo "==> 目标仓库: https://github.com/${USERNAME}/${REPO}"
echo

# 1. 检查远程是否已存在
if git remote get-url origin >/dev/null 2>&1; then
    echo "==> origin 已存在，更新为新地址"
    git remote set-url origin "https://github.com/${USERNAME}/${REPO}.git"
else
    git remote add origin "https://github.com/${USERNAME}/${REPO}.git"
fi

# 2. 推送
echo "==> 正在推送..."
git push -u origin main

echo
echo "✅ 推送完成！"
echo
echo "下一步，别人安装这个 skill:"
echo "  git clone https://github.com/${USERNAME}/${REPO} ~/.claude/skills/paper-download"
echo
echo "你自己也可以在其他电脑安装:"
echo "  git clone https://github.com/${USERNAME}/${REPO} ~/.claude/skills/paper-download"
