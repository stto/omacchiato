import Foundation

// --- private files -------------------------------------------------------------
// Logs and control files live in the user's own folders, never in /tmp, where
// another account can put a file or a symlink there first. The overview and
// the gesture daemon are built on their own, so they hold the same paths and
// checks: keep the three in step.

let logDir = NSString(string: "~/Library/Logs/omacchiato").expandingTildeInPath
let controlDir = NSString(string: "~/.local/state/omacchiato").expandingTildeInPath

// Creates the folder if it is missing, and closes it to other accounts.
func makePrivateDirectory(_ path: String) {
    try? FileManager.default.createDirectory(atPath: path, withIntermediateDirectories: true)
    chmod(path, 0o700)
}

// A message can hold text from outside, such as a network name, so it must
// not start a line of its own.
func oneLine(_ message: String) -> String {
    var out = ""
    for scalar in message.unicodeScalars {
        switch scalar.properties.generalCategory {
        case .control, .lineSeparator, .paragraphSeparator:
            switch scalar {
            case "\n": out += "\\n"
            case "\r": out += "\\r"
            case "\t": out += "\\t"
            default: out += "\\u{\(String(scalar.value, radix: 16))}"
            }
        default:
            out.unicodeScalars.append(scalar)
        }
    }
    return out
}

func appendLog(_ message: String, to path: String) {
    func openLog() -> Int32 { open(path, O_WRONLY | O_APPEND | O_CREAT | O_NOFOLLOW, 0o600) }
    var fd = openLog()
    if fd < 0, errno == ENOENT {
        makePrivateDirectory((path as NSString).deletingLastPathComponent)
        fd = openLog()
    }
    guard fd >= 0 else { return }
    let file = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
    try? file.write(contentsOf: Data("\(Date()) \(oneLine(message))\n".utf8))
}

// The text of a control file, or nil for anything but a plain file that this
// user owns. O_NONBLOCK keeps a FIFO from holding the open.
func readControlFile(_ path: String, owner: uid_t = getuid()) -> String? {
    let fd = open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK)
    guard fd >= 0 else { return nil }
    let file = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
    var info = stat()
    guard fstat(fd, &info) == 0, info.st_mode & S_IFMT == S_IFREG, info.st_uid == owner,
          let data = try? file.read(upToCount: 4096) else { return nil }
    return String(data: data, encoding: .utf8)
}
