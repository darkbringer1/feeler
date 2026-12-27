import AppKit
import ApplicationServices
import Foundation

// Persistent line-delimited JSON-RPC bridge for macOS AXUIElement inspection and actions.
// Protocol (stdin -> stdout):
//   {"cmd":"snapshot","pid":12345}
//   {"cmd":"act","idx":2,"value":"feeler-test"}
//   {"cmd":"quit"}

struct AXNodeInfo: Encodable {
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

struct SnapshotResponse: Encodable {
    let ok: Bool
    let crashed: Bool
    let error: String?
    let inModal: Bool
    let isLoading: Bool
    let heading: String
    let domDigest: String
    let rawDigest: String
    let elements: [AXNodeInfo]
}

struct ActResponse: Encodable {
    let ok: Bool
    let kind: String
    let val: String?
    let error: String?
}

func axAttr<T>(_ el: AXUIElement, _ attr: String) -> T? {
    var ref: CFTypeRef?
    let err = AXUIElementCopyAttributeValue(el, attr as CFString, &ref)
    guard err == .success, let ref else { return nil }
    return ref as? T
}

func axString(_ el: AXUIElement, _ attr: String) -> String {
    if let s: String = axAttr(el, attr) { return s }
    if let n: NSNumber = axAttr(el, attr) { return n.stringValue }
    return ""
}

func axBool(_ el: AXUIElement, _ attr: String, default def: Bool = false) -> Bool {
    if let b: Bool = axAttr(el, attr) { return b }
    if let n: NSNumber = axAttr(el, attr) { return n.boolValue }
    return def
}

func axFrame(_ el: AXUIElement) -> CGRect? {
    var posRef: CFTypeRef?
    var sizeRef: CFTypeRef?
    guard AXUIElementCopyAttributeValue(el, kAXPositionAttribute as CFString, &posRef) == .success,
          AXUIElementCopyAttributeValue(el, kAXSizeAttribute as CFString, &sizeRef) == .success,
          let posVal = posRef, let sizeVal = sizeRef,
          CFGetTypeID(posVal) == AXValueGetTypeID(),
          CFGetTypeID(sizeVal) == AXValueGetTypeID()
    else { return nil }
    var pt = CGPoint.zero
    var sz = CGSize.zero
    AXValueGetValue(posVal as! AXValue, .cgPoint, &pt)
    AXValueGetValue(sizeVal as! AXValue, .cgSize, &sz)
    return CGRect(origin: pt, size: sz)
}

func axChildren(_ el: AXUIElement) -> [AXUIElement] {
    var out: [AXUIElement] = []
    if let kids: [AXUIElement] = axAttr(el, kAXChildrenAttribute) {
        out.append(contentsOf: kids)
    }
    if let sheets: [AXUIElement] = axAttr(el, "AXSheets") {
        for s in sheets where !out.contains(where: { CFEqual($0, s) }) {
            out.append(s)
        }
    }
    return out
}

func normalizeDigits(_ s: String) -> String {
    s.replacingOccurrences(of: #"(?<!-)\b[1-9]\d*\b"#, with: "#", options: .regularExpression)
}

func mapRole(_ axRole: String, _ axSubrole: String) -> String? {
    switch axRole {
    case "AXButton":
        // Skip standard window traffic-light buttons (close/minimize/zoom).
        if ["AXCloseButton", "AXMinimizeButton", "AXZoomButton", "AXFullScreenButton"].contains(axSubrole) {
            return nil
        }
        return "button"
    case "AXLink":
        return "link"
    case "AXTextField", "AXTextArea", "AXSearchField", "AXComboBox":
        return "text_input"
    case "AXCheckBox":
        return "checkbox"
    case "AXPopUpButton", "AXMenuButton":
        return "select"
    case "AXRadioButton":
        return axSubrole == "AXTabButton" ? "tab" : "tab"
    case "AXTab":
        return "tab"
    case "AXMenuItem":
        return "button"
    default:
        return nil
    }
}

final class AXSession {
    var lastElements: [(el: AXUIElement, info: AXNodeInfo)] = []

    func snapshot(pid: pid_t) -> SnapshotResponse {
        if kill(pid, 0) != 0 {
            return SnapshotResponse(ok: false, crashed: true, error: "process_exited", inModal: false, isLoading: false, heading: "", domDigest: "", rawDigest: "", elements: [])
        }
        let appEl = AXUIElementCreateApplication(pid)
        guard let windows: [AXUIElement] = axAttr(appEl, kAXWindowsAttribute), !windows.isEmpty else {
            return SnapshotResponse(ok: true, crashed: false, error: nil, inModal: false, isLoading: false, heading: "", domDigest: "no_window", rawDigest: "no_window", elements: [])
        }

        // Prefer frontmost menu, popover, sheet, or modal dialog if one is open; otherwise main/first window.
        let mainWin = (axAttr(appEl, kAXFocusedWindowAttribute) as AXUIElement?) ?? windows[0]
        var rootEl = mainWin
        var inModal = false

        func findOverlay(_ node: AXUIElement, depth: Int) -> AXUIElement? {
            guard depth < 6 else { return nil }
            let role = axString(node, kAXRoleAttribute)
            if role == "AXMenuBar" || role == "AXPopUpButton" { return nil }
            if role == "AXPopover" || role == "AXSheet" {
                if let f = axFrame(node), f.width >= 20, f.height >= 20 {
                    return node
                }
            }
            for child in axChildren(node) {
                if let hit = findOverlay(child, depth: depth + 1) { return hit }
            }
            return nil
        }

        if let sheets: [AXUIElement] = axAttr(mainWin, "AXSheets"), let sheet = sheets.last {
            rootEl = sheet
            inModal = true
        } else if let overlay = findOverlay(mainWin, depth: 0) {
            rootEl = overlay
            inModal = true
        } else if let modalWin = windows.first(where: {
            let sr = axString($0, kAXSubroleAttribute)
            return sr == "AXDialog" || sr == "AXSheet" || sr == "AXSystemDialog" || sr == "AXPopover"
        }) {
            rootEl = modalWin
            inModal = true
        } else {
            let subrole = axString(mainWin, kAXSubroleAttribute)
            if subrole == "AXDialog" || subrole == "AXSheet" || subrole == "AXSystemDialog" {
                inModal = true
            }
        }

        let winFrame = axFrame(rootEl) ?? axFrame(mainWin) ?? CGRect(x: 0, y: 0, width: 800, height: 600)
        let vw = max(Double(winFrame.width), 1.0)
        let vh = max(Double(winFrame.height), 1.0)
        let heading = axString(rootEl, kAXTitleAttribute).isEmpty ? axString(mainWin, kAXTitleAttribute) : axString(rootEl, kAXTitleAttribute)

        var rawItems: [(el: AXUIElement, role: String, axRole: String, label: String, value: String, placeholder: String, id: String, frame: CGRect, isEmpty: Bool, isActive: Bool, isNav: Bool)] = []
        var staticTexts: [String] = []
        var isLoading = false
        var visited = 0

        func walk(_ node: AXUIElement, depth: Int, inTabGroup: Bool) {
            guard depth < 20, visited < 800 else { return }
            visited += 1

            let axRole = axString(node, kAXRoleAttribute)
            let axSubrole = axString(node, kAXSubroleAttribute)

            if axRole == "AXProgressIndicator" || axRole == "AXBusyIndicator" {
                if let f = axFrame(node), f.width >= 2, f.height >= 2 { isLoading = true }
            }

            // If we hit a sheet inside the window while walking, prefer walking only the sheet.
            if axRole == "AXStaticText" {
                let txt = axString(node, kAXValueAttribute)
                if !txt.isEmpty { staticTexts.append(txt) }
            }

            let nextInTabGroup = inTabGroup || axRole == "AXTabGroup" || axRole == "AXToolbar" || axRole == "AXOutline"

            if let mappedRole = mapRole(axRole, axSubrole) {
                let enabled = axBool(node, kAXEnabledAttribute, default: true)
                if enabled, let f = axFrame(node), f.width >= 2, f.height >= 2 {
                    let title = axString(node, kAXTitleAttribute)
                    let desc = axString(node, kAXDescriptionAttribute)
                    let placeholder = axString(node, kAXPlaceholderValueAttribute)
                    let ident = axString(node, kAXIdentifierAttribute)
                    let valStr = axString(node, kAXValueAttribute)
                    let label = [desc, title, placeholder, ident].first { !$0.isEmpty } ?? ""

                    var isEmpty = false
                    var isActive = false
                    if mappedRole == "text_input" {
                        isEmpty = valStr.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                    } else if mappedRole == "checkbox" {
                        isActive = (valStr == "1" || valStr.lowercased() == "true")
                        isEmpty = !isActive
                    } else if mappedRole == "tab" {
                        isActive = (valStr == "1" || axBool(node, kAXSelectedAttribute, default: false))
                    } else if mappedRole == "select" {
                        isEmpty = false
                    }

                    let isNav = mappedRole == "tab" || nextInTabGroup && mappedRole == "button" && (Double(f.minY - winFrame.minY) / vh < 0.14 || Double(f.minX - winFrame.minX) / vw < 0.22)
                    rawItems.append((node, mappedRole, axRole, String(label.prefix(64)), String(valStr.prefix(64)), String(placeholder.prefix(64)), ident, f, isEmpty, isActive, isNav))
                }
            }

            // Don't descend into popup button menus unless clicked.
            if axRole == "AXPopUpButton" { return }
            for child in axChildren(node) {
                walk(child, depth: depth + 1, inTabGroup: nextInTabGroup)
            }
        }

        walk(rootEl, depth: 0, inTabGroup: false)

        let screenHasUnfilled = rawItems.contains { $0.isEmpty }
        var infos: [AXNodeInfo] = []
        var pairs: [(el: AXUIElement, info: AXNodeInfo)] = []

        for (i, item) in rawItems.prefix(96).enumerated() {
            let lower = item.label.lowercased()
            let isPrimary = lower.range(of: #"submit|save|confirm|send|create|apply|upgrade|authorize|reset|delete|export|run"#, options: .regularExpression) != nil
            let isDanger = lower.range(of: #"delete|purge|remove|destroy|reset|wipe|danger"#, options: .regularExpression) != nil
            let isCancel = lower.range(of: #"cancel|close|back|dismiss"#, options: .regularExpression) != nil

            let cx = min(max(Double(item.frame.midX - winFrame.minX) / vw, 0.0), 1.0)
            let cy = min(max(Double(item.frame.midY - winFrame.minY) / vh, 0.0), 1.0)
            let w = min(max(Double(item.frame.width) / vw, 0.0), 1.0)
            let h = min(max(Double(item.frame.height) / vh, 0.0), 1.0)

            let normLabel = lower.replacingOccurrences(of: #"\d+"#, with: "#", options: .regularExpression)
            let anchor = !item.id.isEmpty ? item.id : String(normLabel.prefix(32))
            let sig = "\(inModal ? "M" : "P")|\(item.role)|\(anchor)"

            let info = AXNodeInfo(
                idx: i,
                sig: sig,
                role: item.role,
                axRole: item.axRole,
                label: item.label,
                value: item.value,
                placeholder: item.placeholder,
                cx: cx,
                cy: cy,
                w: w,
                h: h,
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
            pairs.append((item.el, info))
        }

        lastElements = pairs

        let rawText = staticTexts.joined(separator: " ").prefix(600)
        let normText = normalizeDigits(String(rawText))
        let elemNorm = infos.map { e -> String in
            let nv = e.role == "text_input" ? (e.isEmptyInput ? "0" : "1") : e.value
            return "\(e.sig)=\(nv):\(e.isActive ? 1 : 0)"
        }.joined(separator: ";")
        let elemRaw = infos.map { "\($0.sig)=\($0.value):\($0.isActive ? 1 : 0)" }.joined(separator: ";")

        let domDigest = "\(inModal)|\(heading)|\(normText)|\(elemNorm)"
        let rawDigest = "\(inModal)|\(heading)|\(rawText)|\(elemRaw)"

        return SnapshotResponse(
            ok: true,
            crashed: false,
            error: nil,
            inModal: inModal,
            isLoading: isLoading,
            heading: heading,
            domDigest: domDigest,
            rawDigest: rawDigest,
            elements: infos
        )
    }

    func act(idx: Int, valueOverride: String?) -> ActResponse {
        guard idx >= 0, idx < lastElements.count else {
            return ActResponse(ok: false, kind: "none", val: nil, error: "invalid_idx")
        }
        let (el, info) = lastElements[idx]

        if info.role == "text_input" {
            let ph = (info.placeholder + " " + info.label).lowercased()
            let val: String
            if let override = valueOverride {
                val = override
            } else if ph.contains("email") {
                val = "alex@example.test"
            } else if ph.contains("amount") || ph.contains("budget") || ph.contains("limit") || ph.contains("qty") {
                val = "250"
            } else if ph.contains("url") || ph.contains("http") || ph.contains("webhook") {
                val = "https://hooks.example.test/feeler"
            } else if info.value == "feeler-test" {
                val = "feeler-alt"
            } else {
                val = "feeler-test"
            }

            AXUIElementSetAttributeValue(el, kAXFocusedAttribute as CFString, kCFBooleanTrue)
            let err = AXUIElementSetAttributeValue(el, kAXValueAttribute as CFString, val as CFTypeRef)
            if err == .success {
                AXUIElementPerformAction(el, kAXConfirmAction as CFString)
                return ActResponse(ok: true, kind: "fill", val: val, error: nil)
            }
            return ActResponse(ok: false, kind: "fill", val: val, error: "ax_err_\(err.rawValue)")
        }

        if info.role == "select" {
            // Open popup button menu and select the next menu item (retry once if a focused TextField resigned first responder).
            let curTitle = info.value
            for _ in 0..<2 {
                let openErr = AXUIElementPerformAction(el, kAXPressAction as CFString)
                guard openErr == .success else {
                    return ActResponse(ok: false, kind: "select", val: nil, error: "ax_open_\(openErr.rawValue)")
                }
                for _ in 0..<8 {
                    usleep(25_000)
                    if let children: [AXUIElement] = axAttr(el, kAXChildrenAttribute),
                       let menu = children.first(where: { axString($0, kAXRoleAttribute) == "AXMenu" }),
                       let items: [AXUIElement] = axAttr(menu, kAXChildrenAttribute), !items.isEmpty
                    {
                        let curIdx = items.firstIndex(where: { axString($0, kAXTitleAttribute) == curTitle }) ?? 0
                        let nextIdx = (curIdx + 1) % items.count
                        let chosenTitle = axString(items[nextIdx], kAXTitleAttribute)
                        usleep(35_000)
                        AXUIElementPerformAction(items[nextIdx], kAXPressAction as CFString)
                        usleep(60_000)
                        if axString(el, kAXValueAttribute) != curTitle || items.count == 1 {
                            return ActResponse(ok: true, kind: "select", val: chosenTitle, error: nil)
                        }
                        break
                    }
                }
                AXUIElementPerformAction(el, kAXCancelAction as CFString)
            }
            return ActResponse(ok: false, kind: "select", val: nil, error: "no_menu_change")
        }

        let err = AXUIElementPerformAction(el, kAXPressAction as CFString)
        if err == .success {
            return ActResponse(ok: true, kind: "click", val: nil, error: nil)
        }
        return ActResponse(ok: false, kind: "click", val: nil, error: "ax_err_\(err.rawValue)")
    }
}

let session = AXSession()
let encoder = JSONEncoder()

func send<T: Encodable>(_ obj: T) {
    if let data = try? encoder.encode(obj), let str = String(data: data, encoding: .utf8) {
        print(str)
        fflush(stdout)
    }
}

while let line = readLine() {
    guard let data = line.data(using: .utf8),
          let req = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
          let cmd = req["cmd"] as? String
    else {
        send(ActResponse(ok: false, kind: "error", val: nil, error: "bad_json"))
        continue
    }

    if cmd == "quit" {
        break
    } else if cmd == "snapshot" {
        let pid = pid_t((req["pid"] as? Int) ?? 0)
        send(session.snapshot(pid: pid))
    } else if cmd == "act" {
        let idx = (req["idx"] as? Int) ?? -1
        let val = req["value"] as? String
        send(session.act(idx: idx, valueOverride: val))
    } else {
        send(ActResponse(ok: false, kind: "error", val: nil, error: "unknown_cmd"))
    }
}
