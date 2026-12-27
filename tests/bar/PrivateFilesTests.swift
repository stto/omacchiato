import Foundation
import Testing
@testable import omacchiato_bar

private func scratch() -> String {
    let path = NSTemporaryDirectory() + "omacchiato-private-" + UUID().uuidString
    try? FileManager.default.createDirectory(atPath: path, withIntermediateDirectories: true)
    return path
}

private func mode(_ path: String) -> Int {
    (try? FileManager.default.attributesOfItem(atPath: path))?[.posixPermissions] as? Int ?? -1
}

private func text(_ path: String) -> String? { try? String(contentsOfFile: path, encoding: .utf8) }

@Suite struct PrivateFilesTests {
    @Test("a log line appends to a file only this account can read")
    func append() {
        let dir = scratch()
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let log = dir + "/logs/bar.log"
        appendLog("one", to: log)
        appendLog("two", to: log)
        let lines = (text(log) ?? "").split(separator: "\n")
        #expect(lines.count == 2)
        #expect(lines.first?.hasSuffix(" one") == true)
        #expect(mode(log) == 0o600)
        #expect(mode(dir + "/logs") == 0o700)
    }

    @Test("a log that is a symlink is not written through, whether its target exists or not")
    func symlinkedLog() throws {
        let dir = scratch()
        defer { try? FileManager.default.removeItem(atPath: dir) }
        try "keep\n".write(toFile: dir + "/victim", atomically: true, encoding: .utf8)
        try FileManager.default.createSymbolicLink(atPath: dir + "/a.log", withDestinationPath: dir + "/victim")
        try FileManager.default.createSymbolicLink(atPath: dir + "/b.log", withDestinationPath: dir + "/absent")
        appendLog("x", to: dir + "/a.log")
        appendLog("x", to: dir + "/b.log")
        #expect(text(dir + "/victim") == "keep\n")
        #expect(!FileManager.default.fileExists(atPath: dir + "/absent"))
    }

    @Test("newlines and control characters in a message stay on its one line")
    func escaping() {
        #expect(oneLine("a\nb\r\tc\u{1b}[0m\u{2028}d") == "a\\nb\\r\\tc\\u{1b}[0m\\u{2028}d")
        #expect(oneLine("Äiti's phone – 5G") == "Äiti's phone – 5G")
    }

    @Test("a control file is read only when it is a plain file of this user")
    func controlFile() throws {
        let dir = scratch()
        defer { try? FileManager.default.removeItem(atPath: dir) }
        try "clock\n".write(toFile: dir + "/popup", atomically: true, encoding: .utf8)
        try FileManager.default.createSymbolicLink(atPath: dir + "/link", withDestinationPath: dir + "/popup")
        #expect(readControlFile(dir + "/popup") == "clock\n")
        #expect(readControlFile(dir + "/popup", owner: getuid() + 1) == nil)
        #expect(readControlFile(dir + "/link") == nil)
        #expect(readControlFile(dir) == nil)
        #expect(readControlFile(dir + "/absent") == nil)
    }
}
