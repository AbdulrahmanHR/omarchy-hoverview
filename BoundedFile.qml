import QtQuick
import Quickshell.Io

// Reads a small text file with `cat` through BoundedRun, so never more than
// maxBytes of it and never for longer than timeoutSeconds, and reads it again
// when it changes. The FileView only watches: preload is off and its text is
// never asked for, so Quickshell itself never reads the file.
//   loaded(text)     the whole file, at most maxBytes
//   failed(status)   "failed" (missing or unreadable), "timeout" or
//                    "oversize"; nothing of the file is passed on
QtObject {
  id: file

  property string path: ""
  property int maxBytes: 65536
  property int timeoutSeconds: 3
  // Off: read only when reload() is called
  property bool watch: true

  signal loaded(string text)
  signal failed(string status)

  property bool queued: false
  // Reads started so far; while loaded() or failed() is delivered, the number
  // of the read being delivered
  property int reads: 0
  // Toggled by rewatch(), see there
  property bool armed: true

  function reload() {
    if (file.path === "") return
    if (reader.running) {
      file.queued = true
      return
    }
    file.queued = false
    reader.command = ["cat", "--", file.path]
    if (reader.start()) file.reads++
  }

  // A watch on a file whose folder did not exist yet never fires, so after
  // creating the folder, set the watch up again (and read the file).
  function rewatch() {
    file.armed = false
    file.armed = true
    file.reload()
  }

  onPathChanged: Qt.callLater(function() { file.reload() })
  Component.onCompleted: file.reload()

  property FileView watcher: FileView {
    path: file.watch && file.armed ? file.path : ""
    preload: false
    watchChanges: true
    printErrors: false
    onFileChanged: file.reload()
  }

  property BoundedRun reading: BoundedRun {
    id: reader
    maxBytes: file.maxBytes
    timeoutSeconds: file.timeoutSeconds
    onFinished: function(status, exitCode, text) {
      if (status === "ok") file.loaded(text)
      else file.failed(status)
      // A change that came in during the read is read again
      if (file.queued) Qt.callLater(function() { file.reload() })
    }
  }
}
