import Foundation
import Network
import XCTest

// Official Apple XCUITest HTTP/JSON bridge for feeler iOS Simulator exploration.
// Configure via TEST_RUNNER_FEELER_BUNDLE_ID and TEST_RUNNER_FEELER_PORT.
// Endpoints:
//   GET  /health
//   GET  /snapshot
//   POST /act       {"idx": 0, "value": "optional text"}
//   POST /activate  {"relaunch": false}
//   POST /quit

struct IOSNodeInfo: Encodable {
    let idx: Int
    let sig: String
    let role: String
    let axRole: String
    let label: String
    let value: String
    let placeholder: String
    let cx: Double
    let cy: Double
    let w: Double
    let h: Double
    let isPrimary: Bool
    let isDanger: Bool
    let isCancel: Bool
    let isNav: Bool
    let inModal: Bool
    let isEmptyInput: Bool
    let isActive: Bool
    let hasUnfilledSibling: Bool
}

struct IOSSnapshotResponse: Encodable {
    let ok: Bool
    let crashed: Bool
    let appState: Int
    let error: String?
    let inModal: Bool
    let isLoading: Bool
    let heading: String
    let domDigest: String
    let rawDigest: String
    let elements: [IOSNodeInfo]
}

struct IOSActResponse: Encodable {
    let ok: Bool
    let kind: String
    let val: String?
    let error: String?
}

final class FeelerBridgeTests: XCTestCase {
    private var targetApp: XCUIApplication!
    private var lastCoords: [(x: CGFloat, y: CGFloat, info: IOSNodeInfo)] = []
    private let encoder = JSONEncoder()

    override func setUpWithError() throws {
        continueAfterFailure = true
    }

    func testServeBridge() throws {
        let env = ProcessInfo.processInfo.environment
        let bundleId = env["FEELER_BUNDLE_ID"] ?? "com.apple.Preferences"
        let portNum = UInt16(env["FEELER_PORT"] ?? "19876") ?? 19876
        let relaunchOnStart = (env["FEELER_RELAUNCH"] ?? "0") == "1"

        targetApp = XCUIApplication(bundleIdentifier: bundleId)
        if relaunchOnStart {
            targetApp.terminate()
            targetApp.launch()
        } else {
            targetApp.activate()
        }

        let doneExp = expectation(description: "feeler_ios_bridge_done")
        let queue = DispatchQueue(label: "com.feeler.ios.http")
        let listener = try NWListener(using: .tcp, on: NWEndpoint.Port(rawValue: portNum)!)

        listener.newConnectionHandler = { [weak self] conn in
            conn.start(queue: queue)
            self?.handleConnection(conn, bundleId: bundleId, doneExp: doneExp)
        }
        listener.start(queue: queue)

        wait(for: [doneExp], timeout: 1800)
        listener.cancel()
    }

    private func handleConnection(_ conn: NWConnection, bundleId: String, doneExp: XCTestExpectation) {
        conn.receive(minimumIncompleteLength: 1, maximumLength: 65536) { [weak self] data, _, _, _ in
            guard let self, let data, let raw = String(data: data, encoding: .utf8) else {
                conn.cancel()
                return
            }
            let lines = raw.components(separatedBy: "\r\n")
            let parts = (lines.first ?? "").split(separator: " ")
            let method = parts.count >= 1 ? String(parts[0]) : "GET"
            let path = parts.count >= 2 ? String(parts[1]) : "/"
            let bodyStr = raw.components(separatedBy: "\r\n\r\n").dropFirst().joined(separator: "\r\n\r\n")
            let bodyObj = (try? JSONSerialization.jsonObject(with: Data(bodyStr.utf8))) as? [String: Any] ?? [:]

            var responseJSON = "{\"ok\":false}"
            var shouldQuit = false

            DispatchQueue.main.sync {
                if method == "GET" && path == "/health" {
                    let st = self.targetApp.state.rawValue
                    responseJSON = "{\"ok\":true,\"bundleId\":\"\(bundleId)\",\"state\":\(st)}"
                } else if method == "GET" && path == "/snapshot" {
                    let snap = self.takeSnapshot()
                    if let d = try? self.encoder.encode(snap), let s = String(data: d, encoding: .utf8) {
                        responseJSON = s
                    }
                } else if method == "POST" && path == "/act" {
                    let idx = (bodyObj["idx"] as? Int) ?? -1
                    let val = bodyObj["value"] as? String
                    let res = self.performAction(idx: idx, valueOverride: val)
                    if let d = try? self.encoder.encode(res), let s = String(data: d, encoding: .utf8) {
                        responseJSON = s
                    }
                } else if method == "POST" && path == "/activate" {
                    let relaunch = (bodyObj["relaunch"] as? Bool) ?? false
                    if relaunch {
                        self.targetApp.terminate()
                        self.targetApp.launch()
                    } else {
                        self.targetApp.activate()
                    }
                    responseJSON = "{\"ok\":true,\"state\":\(self.targetApp.state.rawValue)}"
                } else if method == "POST" && path == "/quit" {
                    responseJSON = "{\"ok\":true}"
                    shouldQuit = true
                }
            }

            let http = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: \(responseJSON.utf8.count)\r\nConnection: close\r\n\r\n\(responseJSON)"
            conn.send(content: Data(http.utf8), completion: .contentProcessed { _ in
                conn.cancel()
                if shouldQuit {
                    doneExp.fulfill()
                }
            })
        }
    }

    private func mapElementType(_ type: XCUIElement.ElementType) -> (role: String, axName: String)? {
        switch type {
        case .button: return ("button", "XCUIButton")
        case .link: return ("link", "XCUILink")
        case .textField, .secureTextField, .searchField: return ("text_input", "XCUITextField")
        case .switch, .checkBox: return ("checkbox", "XCUISwitch")
        case .pickerWheel, .segmentedControl: return ("select", "XCUIPicker")
        case .tab: return ("tab", "XCUITab")
        default: return nil
        }
    }

    private func normalizeDigits(_ s: String) -> String {
        s.replacingOccurrences(of: #"(?<!-)\b[1-9]\d*\b"#, with: "#", options: .regularExpression)
    }

    private func takeSnapshot() -> IOSSnapshotResponse {
        let state = targetApp.state
        if state == .notRunning {
            return IOSSnapshotResponse(
                ok: false, crashed: true, appState: Int(state.rawValue), error: "app_not_running",
                inModal: false, isLoading: false, heading: "", domDigest: "crashed", rawDigest: "crashed", elements: []
            )
        }
        guard let rootSnap = try? targetApp.snapshot() else {
            return IOSSnapshotResponse(
                ok: false, crashed: false, appState: Int(state.rawValue), error: "snapshot_failed",
                inModal: false, isLoading: false, heading: "", domDigest: "err", rawDigest: "err", elements: []
            )
        }

        let screenFrame = rootSnap.frame
        let vw = max(Double(screenFrame.width), 1.0)
        let vh = max(Double(screenFrame.height), 1.0)

        // Check if an alert or sheet is active.
        var modalNode: XCUIElementSnapshot? = nil
        func findModal(_ node: XCUIElementSnapshot, depth: Int) {
            guard depth < 8, modalNode == nil else { return }
            if (node.elementType == .alert || node.elementType == .sheet) && node.frame.width >= 40 && node.frame.height >= 40 {
                modalNode = node
                return
            }
            for c in node.children { findModal(c, depth: depth + 1) }
        }
        findModal(rootSnap, depth: 0)

        let walkRoot = modalNode ?? rootSnap
        let inModal = modalNode != nil

        var rawItems: [(snap: XCUIElementSnapshot, role: String, axName: String, label: String, val: String, placeholder: String, isEmpty: Bool, isActive: Bool, isNav: Bool)] = []
        var staticTexts: [String] = []
        var isLoading = false
        var heading = ""
        var visited = 0

        func walk(_ node: XCUIElementSnapshot, depth: Int, inNavContainer: Bool) {
            guard depth < 24, visited < 900 else { return }
            // Never tap keys or Dictate inside the iOS software keyboard.
            if node.elementType == .keyboard { return }
            visited += 1

            if (node.elementType == .activityIndicator || node.elementType == .progressIndicator) && node.frame.width >= 2 && node.frame.height >= 2 {
                isLoading = true
            }

            if node.elementType == .staticText {
                let t = node.label.trimmingCharacters(in: .whitespacesAndNewlines)
                if !t.isEmpty {
                    staticTexts.append(t)
                    if heading.isEmpty && node.frame.minY < screenFrame.minY + 140 {
                        heading = String(t.prefix(64))
                    }
                }
            }

            let nextNav = inNavContainer || node.elementType == .tabBar || node.elementType == .navigationBar || node.elementType == .segmentedControl

            if let (role, axName) = mapElementType(node.elementType), node.isEnabled {
                let f = node.frame
                let inBounds = f.width >= 4 && f.height >= 4 && f.maxX > 0 && f.minX < screenFrame.width && f.maxY > 0 && f.minY < screenFrame.height
                if inBounds {
                    let valStr = (node.value as? String) ?? (node.value as? NSNumber)?.stringValue ?? ""
                    let ph = node.placeholderValue ?? ""
                    let lbl = [node.label, node.title, ph, node.identifier].first { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty } ?? ""
                    let ignoredSystemLabels: Set<String> = [
                        "Sheet Grabber", "Sayfa Yakalayıcı",
                        "Dictate", "Dikte",
                        "Next keyboard", "Sonraki klavye",
                    ]
                    if !ignoredSystemLabels.contains(lbl) {
                        var isEmpty = false
                        var isActive = node.isSelected
                        if role == "text_input" {
                            let cleanVal = valStr.trimmingCharacters(in: .whitespacesAndNewlines)
                            isEmpty = cleanVal.isEmpty || (!ph.isEmpty && cleanVal == ph)
                        } else if role == "checkbox" {
                            isActive = (valStr == "1" || valStr.lowercased() == "true" || node.isSelected)
                            isEmpty = !isActive
                        }

                        let isNav = (role == "tab") || (nextNav && (Double(f.minY) / vh < 0.14 || Double(f.maxY) / vh > 0.86))
                        let effectiveRole = (node.elementType == .button && inNavContainer && Double(f.maxY) / vh > 0.86) ? "tab" : role
                        rawItems.append((node, effectiveRole, axName, String(lbl.prefix(64)), String(valStr.prefix(64)), String(ph.prefix(64)), isEmpty, isActive, isNav))
                    }
                }
            }

            for child in node.children {
                walk(child, depth: depth + 1, inNavContainer: nextNav)
            }
        }

        walk(walkRoot, depth: 0, inNavContainer: false)

        let screenHasUnfilled = rawItems.contains { $0.isEmpty }
        var infos: [IOSNodeInfo] = []
        var coords: [(x: CGFloat, y: CGFloat, info: IOSNodeInfo)] = []

        for (i, item) in rawItems.prefix(96).enumerated() {
            let f = item.snap.frame
            let lower = item.label.lowercased()
            let isPrimary = lower.range(of: #"submit|save|confirm|send|create|apply|upgrade|authorize|reset|delete|export|run|done|continue|next|add"#, options: .regularExpression) != nil
            let isDanger = lower.range(of: #"delete|purge|remove|destroy|reset|wipe|danger|sil|kaldır"#, options: .regularExpression) != nil
            let isCancel = lower.range(of: #"cancel|close|back|dismiss|iptal|kapat|geri"#, options: .regularExpression) != nil

            let normLabel = lower.replacingOccurrences(of: #"\d+"#, with: "#", options: .regularExpression)
            let rawId = item.snap.identifier
            // Avoid collapsing distinct children that inherit a screen-level accessibilityIdentifier.
            let useId = !rawId.isEmpty && !rawId.contains(".screen.")
            let anchor = useId ? rawId : String(normLabel.prefix(32))
            let sig = "\(inModal ? "M" : "P")|\(item.role)|\(anchor)"

            let info = IOSNodeInfo(
                idx: i,
                sig: sig,
                role: item.role,
                axRole: item.axName,
                label: item.label,
                value: item.val,
                placeholder: item.placeholder,
                cx: min(max(Double(f.midX) / vw, 0.0), 1.0),
                cy: min(max(Double(f.midY) / vh, 0.0), 1.0),
                w: min(max(Double(f.width) / vw, 0.0), 1.0),
                h: min(max(Double(f.height) / vh, 0.0), 1.0),
                isPrimary: isPrimary,
                isDanger: isDanger,
                isCancel: isCancel,
                isNav: item.isNav,
                inModal: inModal,
                isEmptyInput: item.isEmpty,
                isActive: item.isActive,
                hasUnfilledSibling: item.role == "button" && screenHasUnfilled
            )
            infos.append(info)
            coords.append((f.midX, f.midY, info))
        }

        lastCoords = coords

        let rawText = staticTexts.joined(separator: " ").prefix(600)
        let normText = normalizeDigits(String(rawText))
        let elemNorm = infos.map { e -> String in
            let nv = e.role == "text_input" ? (e.isEmptyInput ? "0" : "1") : e.value
            return "\(e.sig)=\(nv):\(e.isActive ? 1 : 0)"
        }.joined(separator: ";")
        let elemRaw = infos.map { "\($0.sig)=\($0.value):\($0.isActive ? 1 : 0)" }.joined(separator: ";")

        let domDigest = "\(inModal)|\(heading)|\(normText)|\(elemNorm)"
        let rawDigest = "\(inModal)|\(heading)|\(rawText)|\(elemRaw)"

        return IOSSnapshotResponse(
            ok: true,
            crashed: false,
            appState: Int(state.rawValue),
            error: nil,
            inModal: inModal,
            isLoading: isLoading,
            heading: heading.isEmpty ? "iOS" : heading,
            domDigest: domDigest,
            rawDigest: rawDigest,
            elements: infos
        )
    }

    private func performAction(idx: Int, valueOverride: String?) -> IOSActResponse {
        guard idx >= 0, idx < lastCoords.count else {
            return IOSActResponse(ok: false, kind: "none", val: nil, error: "invalid_idx")
        }
        let target = lastCoords[idx]
        let coord = targetApp.coordinate(withNormalizedOffset: .zero).withOffset(CGVector(dx: target.x, dy: target.y))

        if target.info.role == "text_input" {
            let ph = (target.info.placeholder + " " + target.info.label).lowercased()
            let val: String
            if let override = valueOverride {
                val = override
            } else if ph.contains("email") {
                val = "alex@example.test"
            } else if ph.contains("amount") || ph.contains("budget") || ph.contains("limit") {
                val = "250"
            } else if ph.contains("url") || ph.contains("http") || ph.contains("link") {
                val = "https://example.test/feeler"
            } else if target.info.value == "feeler-test" {
                val = "feeler-alt"
            } else {
                val = "feeler-test"
            }

            coord.tap()
            usleep(180_000)
            targetApp.typeText(val)
            return IOSActResponse(ok: true, kind: "fill", val: val, error: nil)
        }

        coord.tap()
        return IOSActResponse(ok: true, kind: "click", val: nil, error: nil)
    }
}
