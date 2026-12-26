import AppKit
import SwiftUI

// LedgerMac: Real native SwiftUI macOS benchmark app with 5 realistic seeded bugs:
//   1. dead_export_btn       - Overview "Export Ledger" button is a no-op
//   2. transfer_express_err  - Transfers: fill recipient + amount + select Express + Send -> stderr RUNTIME_ERROR
//   3. filter_combo_err      - Accounts: switch to Savings + toggle Freeze Account -> stderr RUNTIME_ERROR
//   4. settings_save_err     - Settings: edit workspace name without enabling alerts + Save -> stderr RUNTIME_ERROR
//   5. danger_wipe_crash     - Settings -> Danger Zone sheet -> Check "Confirm wipe" -> Confirm Wipe -> fatalError() (real SIGTRAP crash!)

func logBug(_ id: String, errorMsg: String? = nil) {
    let line = "[RATTLE_BUG] \(id)\n"
    FileHandle.standardError.write(Data(line.utf8))
    if let errorMsg {
        let err = "[RUNTIME_ERROR] \(errorMsg)\n"
        FileHandle.standardError.write(Data(err.utf8))
    }
}

enum AppSection: String, CaseIterable, Identifiable {
    case overview = "Overview"
    case transfers = "Transfers"
    case accounts = "Accounts"
    case settings = "Settings"
    var id: String { rawValue }
}

final class LedgerModel: ObservableObject {
    @Published var section: AppSection = .overview
    @Published var itemCount: Int = 0
    @Published var overviewMsg: String = ""

    @Published var recipient: String = ""
    @Published var amount: String = ""
    @Published var rail: String = "ACH"
    @Published var transferMsg: String = ""

    @Published var accountTab: String = "Checking"
    @Published var checkingFrozen: Bool = false
    @Published var savingsFrozen: Bool = false
    @Published var accountMsg: String = ""

    @Published var workspaceName: String = "Studio"
    @Published var alertsEnabled: Bool = false
    @Published var settingsMsg: String = ""
    @Published var showWipeSheet: Bool = false
    @Published var confirmWipe: Bool = false
    @Published var wipeMsg: String = ""

    let crashOnWipe: Bool = ProcessInfo.processInfo.arguments.contains("--crash-on-wipe")
}

struct ContentView: View {
    @ObservedObject var model: LedgerModel

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 8) {
                ForEach(AppSection.allCases) { sec in
                    Button(sec.rawValue) {
                        model.section = sec
                    }
                    .accessibilityIdentifier("nav-\(sec.rawValue.lowercased())")
                    .buttonStyle(.bordered)
                }
            }
            Divider()

            switch model.section {
            case .overview:
                overviewView
            case .transfers:
                transfersView
            case .accounts:
                accountsView
            case .settings:
                settingsView
            }

            Spacer()
        }
        .padding(18)
        .frame(width: 560, height: 380)
        .sheet(isPresented: $model.showWipeSheet) {
            wipeSheet
        }
    }

    var overviewView: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Ledger Overview").font(.title2.bold())
            Text("Queued entries: \(model.itemCount)").foregroundStyle(.secondary)
            HStack(spacing: 10) {
                Button("Export Ledger") {
                    // Bug 1: dead button (produces no UI change)
                    logBug("dead_export_btn")
                }
                .accessibilityIdentifier("btn-export-ledger")

                Button("Add Entry") {
                    model.itemCount += 1
                    model.overviewMsg = "Entry queued."
                }
                .accessibilityIdentifier("btn-add-entry")

                Button("Go to Transfers") {
                    model.section = .transfers
                }
                .accessibilityIdentifier("btn-goto-transfers")
            }
            if !model.overviewMsg.isEmpty {
                Text(model.overviewMsg).font(.callout)
            }
        }
    }

    var transfersView: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Send Transfer").font(.title2.bold())
            HStack(spacing: 10) {
                TextField("Recipient name", text: $model.recipient)
                    .accessibilityIdentifier("input-recipient")
                TextField("Transfer amount", text: $model.amount)
                    .accessibilityIdentifier("input-amount")
            }
            Picker("Transfer rail", selection: $model.rail) {
                Text("ACH").tag("ACH")
                Text("Domestic Wire").tag("Domestic Wire")
                Text("Express Wire").tag("Express Wire")
            }
            .accessibilityIdentifier("picker-rail")
            .frame(width: 240)

            Button("Send Transfer") {
                if model.recipient.trimmingCharacters(in: .whitespaces).isEmpty ||
                   model.amount.trimmingCharacters(in: .whitespaces).isEmpty {
                    model.transferMsg = "Recipient and amount are required."
                    return
                }
                if model.rail == "Express Wire" {
                    // Bug 2: runtime error on Express Wire
                    logBug("transfer_express_err", errorMsg: "ExpressWireRouter nil for recipient \(model.recipient)")
                    model.transferMsg = "Express router failed."
                } else {
                    model.transferMsg = "Transfer queued via \(model.rail)."
                }
            }
            .accessibilityIdentifier("btn-send-transfer")

            if !model.transferMsg.isEmpty {
                Text(model.transferMsg).font(.callout)
            }
        }
    }

    var accountsView: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Accounts").font(.title2.bold())
            HStack(spacing: 8) {
                Button("Checking") { model.accountTab = "Checking"; model.accountMsg = "" }
                    .accessibilityIdentifier("tab-checking")
                Button("Savings") { model.accountTab = "Savings"; model.accountMsg = "" }
                    .accessibilityIdentifier("tab-savings")
            }
            let frozen = model.accountTab == "Checking" ? model.checkingFrozen : model.savingsFrozen
            Text("\(model.accountTab) status: \(frozen ? "Frozen" : "Active")")
            Button(frozen ? "Unfreeze Account" : "Freeze Account") {
                if model.accountTab == "Checking" {
                    model.checkingFrozen.toggle()
                    model.accountMsg = "Checking updated."
                } else {
                    // Bug 3: Savings freeze hook error
                    model.savingsFrozen.toggle()
                    logBug("filter_combo_err", errorMsg: "SavingsFreezeHook missing sub-account handler")
                    model.accountMsg = "Savings freeze error."
                }
            }
            .accessibilityIdentifier("btn-freeze-\(model.accountTab.lowercased())")

            if !model.accountMsg.isEmpty {
                Text(model.accountMsg).font(.callout)
            }
        }
    }

    var settingsView: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Workspace Settings").font(.title2.bold())
            TextField("Workspace name", text: $model.workspaceName)
                .accessibilityIdentifier("input-workspace")
            Toggle("Enable alerts", isOn: $model.alertsEnabled)
                .accessibilityIdentifier("chk-alerts")
            HStack(spacing: 10) {
                Button("Save Settings") {
                    if !model.alertsEnabled && model.workspaceName != "Studio" {
                        // Bug 4: saving renamed workspace before alerts initialized
                        logBug("settings_save_err", errorMsg: "NotificationChannel uninitialized on workspace rename")
                        model.settingsMsg = "Sync failed."
                    } else {
                        model.settingsMsg = "Saved \(model.workspaceName)."
                    }
                }
                .accessibilityIdentifier("btn-save-settings")

                Button("Reset Vault") {
                    model.confirmWipe = false
                    model.wipeMsg = ""
                    model.showWipeSheet = true
                }
                .accessibilityIdentifier("btn-open-wipe")
            }
            if !model.settingsMsg.isEmpty {
                Text(model.settingsMsg).font(.callout)
            }
        }
    }

    var wipeSheet: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Reset Vault").font(.title3.bold())
            Toggle("Confirm permanent wipe", isOn: $model.confirmWipe)
                .accessibilityIdentifier("chk-confirm-wipe")
            HStack(spacing: 10) {
                Button("Confirm Wipe") {
                    if !model.confirmWipe {
                        model.wipeMsg = "Check confirmation first."
                        return
                    }
                    // Bug 5: deep sheet flow triggers runtime error or real SIGTRAP fatalError crash!
                    logBug("danger_wipe_crash", errorMsg: "Fatal vault wipe dereferenced nil keystore")
                    if model.crashOnWipe {
                        fatalError("Vault keystore nil during wipe")
                    }
                    model.showWipeSheet = false
                    model.settingsMsg = "Vault reset error."
                }
                .accessibilityIdentifier("btn-confirm-wipe")

                Button("Cancel") {
                    model.showWipeSheet = false
                }
                .accessibilityIdentifier("btn-cancel-wipe")
            }
            if !model.wipeMsg.isEmpty {
                Text(model.wipeMsg).font(.callout)
            }
        }
        .padding(20)
        .frame(width: 340, height: 180)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    var window: NSWindow!
    let model = LedgerModel()

    func applicationDidFinishLaunching(_ notification: Notification) {
        let view = ContentView(model: model)
        window = NSWindow(
            contentRect: NSRect(x: 120, y: 120, width: 560, height: 380),
            styleMask: [.titled, .closable, .miniaturizable],
            backing: .buffered,
            defer: false
        )
        window.title = "LedgerMac"
        window.contentView = NSHostingView(rootView: view)
        window.makeKeyAndOrderFront(nil)
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()
