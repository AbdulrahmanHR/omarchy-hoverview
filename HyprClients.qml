import QtQuick

// `hyprctl -j clients`, read for the hover card and bar occupancy. The answer
// is capped at maxBytes and timeoutSeconds by BoundedRun, so the shell never
// buffers or parses more than that. Requests are merged: one waits
// debounceMs, one run is in flight at a time, and requests made meanwhile
// lead to a single run after it. Only a complete answer that parses to an
// array is passed on; a timed-out, oversized, failed or malformed one is
// dropped, and the previous list stays in use.
QtObject {
  id: feed

  property int maxBytes: 2 * 1024 * 1024
  property int timeoutSeconds: 3
  property int debounceMs: 40
  property var command: ["hyprctl", "-j", "clients"]

  // updated(clients): the parsed array, from a complete answer
  signal updated(var clients)
  // rejected(status): "timeout", "oversize", "failed" or "malformed"
  signal rejected(string status)

  property bool pending: false
  // The last run's outcome, so a failure is only logged when it starts
  property string lastStatus: "ok"

  function refresh() {
    if (run.running) {
      feed.pending = true
      return
    }
    if (!debounce.running) debounce.start()
  }

  property Timer debounceTimer: Timer {
    id: debounce
    interval: feed.debounceMs
    repeat: false
    onTriggered: {
      feed.pending = false
      run.command = feed.command
      run.start()
    }
  }

  property BoundedRun clientsRun: BoundedRun {
    id: run
    maxBytes: feed.maxBytes
    timeoutSeconds: feed.timeoutSeconds
    onFinished: function(status, exitCode, text) {
      var data = null
      if (status === "ok") {
        try {
          data = JSON.parse(text)
        } catch (e) {
          data = null
        }
        if (!Array.isArray(data)) status = "malformed"
      }
      if (status !== feed.lastStatus && status !== "ok") {
        console.warn("Hoverview: hyprctl clients " + (status === "oversize"
          ? "answer is over " + feed.maxBytes + " bytes" : status) + "; keeping the previous window list")
      }
      feed.lastStatus = status
      if (status === "ok") feed.updated(data)
      else feed.rejected(status)
      if (feed.pending) feed.refresh()
    }
  }
}
