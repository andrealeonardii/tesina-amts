set -eu
mode=$(java -Xmx64m -cp /opt/tesina SchemaCheck)
case "$mode" in
  install) INSTALL_TB=true LOAD_DEMO=false start-tb-node.sh ;;
  ready) ;;
  *) echo 'Stato dello schema inatteso.' >&2; exit 2 ;;
esac
java -Xmx40m -cp /opt/tesina SchemaCheck telemetry &
exec start-tb-node.sh
