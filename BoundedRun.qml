import QtQuick
import Quickshell.Io

// Runs a command through bounded-run.sh, so the shell never holds more than
// maxBytes of its output and never waits on it longer than timeoutSeconds.
// One run at a time: start() refuses while a run is active, and an active run
// stays active until finished() has been delivered.
//
// finished(status, exitCode, text), once per run, after the process exited:
//   "ok"        exit 0; text is the complete output
//   "failed"    nonzero exit; text is the complete output (may be partial
//               data from the command, so only messages should use it)
//   "timeout"   killed at the time limit; text is ""
//   "oversize"  wrote more than maxBytes; text is ""
//   "stopped"   stop() was called; text is ""
QtObject {
  id: run

  property var command: []
  property int maxBytes: 65536
  property int timeoutSeconds: 3
  // Keep the command's stderr instead of its stdout (stdout is discarded)
  property bool captureStderr: false

  readonly property bool running: run.active
  property bool active: false

  signal finished(string status, int exitCode, string text)

  readonly property string helper: decodeURIComponent(Qt.resolvedUrl("bounded-run.sh").toString().replace(/^file:\/\//, ""))

  property int exitCode: -1
  property bool crashed: false
  property bool killed: false
  property bool stopped: false

  function start() {
    if (run.active || !run.command || run.command.length === 0) return false
    run.active = true
    run.exitCode = -1
    run.crashed = false
    run.killed = false
    run.stopped = false
    proc.command = ["bash", run.helper, run.captureStderr ? "--stderr" : "--stdout",
      String(run.maxBytes), String(run.timeoutSeconds)].concat(run.command)
    proc.running = true
    watchdog.restart()
    return true
  }

  function deliver() {
    if (!run.active || proc.running) return
    var status = "ok"
    var text = ""
    if (run.stopped) status = "stopped"
    else if (run.killed || run.exitCode === 124) status = "timeout"
    else if (run.exitCode === 125) status = "oversize"
    else if (run.crashed || run.exitCode !== 0) status = "failed"
    if (!run.stopped && !run.killed && !run.crashed && (status === "ok" || status === "failed")) text = String(collector.text || "")
    run.active = false
    run.finished(status, run.exitCode, text)
  }

  // Ends the run early; finished() still comes, with "stopped"
  function stop() {
    if (!proc.running) return
    run.stopped = true
    proc.signal(9)
  }

  property Process runner: Process {
    id: proc
    stdout: StdioCollector {
      id: collector
      waitForEnd: true
    }
    onExited: function(exitCode, exitStatus) {
      run.exitCode = exitCode
      run.crashed = exitStatus !== 0
    }
    // Deferred: the process still reports running while it signals exit
    onRunningChanged: {
      if (!running) {
        watchdog.stop()
        Qt.callLater(function() { run.deliver() })
      }
    }
  }

  // bounded-run.sh enforces the limit itself; this only covers the helper
  // being stopped, stuck or never started, a few seconds after the limit.
  property Timer limitTimer: Timer {
    id: watchdog
    interval: (run.timeoutSeconds + 4) * 1000
    repeat: false
    onTriggered: {
      if (proc.running) {
        run.killed = true
        proc.signal(9)
      } else {
        // The helper never started, so no exit will come
        run.crashed = true
        run.deliver()
      }
    }
  }
}
