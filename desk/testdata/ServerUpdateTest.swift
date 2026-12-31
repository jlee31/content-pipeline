import Foundation

@main
struct ServerUpdateTest {
    static func main() {
        func needsUpdate(_ board: String, _ installed: String? = "new", _ root: String? = "/project") -> Bool {
            return ServerUpdate.shouldRequestRestart(data: Data(board.utf8), installed: installed, root: root)
        }
        let idle = #"{"root":"/project","version":"old","jobs":[]}"#
        precondition(needsUpdate(idle))
        precondition(needsUpdate(#"{"root":"/project","version":"old","jobs":null}"#))
        precondition(!needsUpdate(idle, "old"))
        precondition(!needsUpdate(idle, "new", "/other"))
        precondition(!needsUpdate(idle, nil))
        precondition(!needsUpdate(idle, "new", nil))
        precondition(!needsUpdate("unavailable"))
        precondition(!needsUpdate(#"{"root":"/project","version":"old","jobs":[{"running":true}]}"#))
        precondition(needsUpdate(#"{"root":"/project","version":"old","jobs":[{"running":false}]}"#))
        precondition(!needsUpdate(#"{"root":"/project","version":"dev","jobs":[]}"#))
    }
}
