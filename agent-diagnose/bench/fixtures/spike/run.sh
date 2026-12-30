# usage: run.sh <name> [LOGIN_ONLY=1]
n=$1; shift; cd /tmp/agent-bench-spike; d=results/$n; mkdir -p $d
export CLAUDE_CODE_OAUTH_TOKEN="$(cat ~/.config/agent-bench/claude-token)"
podman create --name ab-$n --init --shm-size=1g --sysctl net.ipv6.conf.all.disable_ipv6=1 --sysctl net.ipv6.conf.default.disable_ipv6=1 -e CLAUDE_CODE_OAUTH_TOKEN -e DISABLE_AUTOUPDATER=1 ${1:+-e $1} agent-bench:before node /tmp/run.js >/dev/null
cp ~/.config/agent-bench/alpha-auth.json auth.tmp.json; chmod 644 auth.tmp.json; podman cp auth.tmp.json ab-$n:/tmp/auth.json; rm auth.tmp.json
for f in run.js prompt.txt shim; do podman cp $f ab-$n:/tmp/$f; done; podman cp empty ab-$n:/out
podman start -a ab-$n | tee $d/run.log
podman cp ab-$n:/out/. $d/; podman cp ab-$n:/home/node/.claude/projects $d/projects 2>/dev/null; podman rm -f ab-$n >/dev/null
