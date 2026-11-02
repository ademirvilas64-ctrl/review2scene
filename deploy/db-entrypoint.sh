#!/bin/bash
# 滚动发布时新旧数据库实例会同时挂上这个卷，而且可能在不同机器上（共享文件存储，文件锁跨机器不生效）。
# 在用数据卷的实例每 2 秒往租约文件写一次心跳；新实例等旧实例写下 released、或心跳停 30 秒才启动。
# 数据库组件不能配健康检查：新实例排队时要先算"已就绪"，平台才会去停旧实例。
set -u
LEASE=/var/lib/postgresql/data/.r2s-db.lease
STALE_S=30
NO_LEASE_WAIT_S=${R2S_DB_NO_LEASE_WAIT:-45}  # 没有租约文件时（上一个实例不写心跳），先等过平台的终止宽限
ME="$HOSTNAME $$ $RANDOM"

read_lease() { cat "$LEASE" 2>/dev/null; }
write_lease() { printf '%s\n' "$1" > "$LEASE"; }  # 原地覆盖：共享存储上换名写入，别的机器可能读到旧内容
nap() { sleep "$1" & wait $!; }  # 等待中收到停止信号能立即处理

trap 'exit 143' INT TERM
if [ ! -e "$LEASE" ]; then
  echo "r2s: 没有租约记录，先等 ${NO_LEASE_WAIT_S} 秒，确保之前的实例已退出"
  nap "$NO_LEASE_WAIT_S"
fi
last=$(read_lease); quiet=0; told=0
while [ -e "$LEASE" ]; do
  case "$last" in released*|"$HOSTNAME "*) break ;; esac  # 旧实例已释放，或是本实例上次留下的
  [ "$quiet" -ge "$STALE_S" ] && { echo "r2s: 心跳停了 ${STALE_S} 秒，接手数据卷"; break; }
  [ "$told" = 1 ] || { echo "r2s: 另一个数据库实例还在使用数据卷，等它退出"; told=1; }
  nap 2
  now=$(read_lease)
  if [ "$now" = "$last" ]; then quiet=$((quiet + 2)); else last=$now; quiet=0; fi
done

beat=1
write_lease "$ME $beat"
nap 3
case "$(read_lease)" in "$ME "*) ;; *) echo "r2s: 数据卷已被另一个实例接手"; exit 1 ;; esac

docker-entrypoint.sh "$@" &
pg=$!
trap 'kill -INT "$pg" 2>/dev/null' INT TERM  # 快速停机；停机写盘期间心跳照写
while kill -0 "$pg" 2>/dev/null; do
  beat=$((beat + 1))
  write_lease "$ME $beat"
  nap 2
done
wait "$pg"
rc=$?
[ "$rc" = 0 ] && write_lease "released $ME"
exit "$rc"
