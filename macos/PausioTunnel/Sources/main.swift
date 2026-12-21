import AppKit
import ServiceManagement

final class TunnelMenu: NSObject, NSApplicationDelegate {
    private let defaults = UserDefaults.standard
    private var config: TunnelConfig {
        TunnelConfig(binary: defaults.string(forKey: "binary") ?? TunnelConfig.defaultBinary,
                     profile: defaults.string(forKey: "profile") ?? "pausio")
    }
    private var item: NSStatusItem!
    private let menu = NSMenu()
    private let heading = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private let detail = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private var connectItem: NSMenuItem!
    private var restartItem: NSMenuItem!
    private var dashboardItem: NSMenuItem!
    private var settingsItem: NSMenuItem!
    private var loginItem: NSMenuItem!
    private var process: Process?
    private var control: FileHandle?
    private var runDirectory: URL?
    private var currentBase: URL?
    private var timer: Timer?
    private var inFlight = false
    private var generation = UUID()
    private var started: Date?
    private var state: TunnelState = .disconnected
    private var note = ""
    private var restartPending = false
    private var quitting = false
    private var history: [String] = []

    func applicationDidFinishLaunching(_ notification: Notification) {
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        menu.autoenablesItems = false
        heading.isEnabled = false
        detail.isEnabled = false
        menu.addItem(heading)
        menu.addItem(detail)
        menu.addItem(.separator())
        connectItem = add("Connetti", #selector(toggle))
        restartItem = add("Riavvia tunnel", #selector(restart))
        dashboardItem = add("Apri log del tunnel", #selector(dashboard))
        _ = add("Diagnostica locale", #selector(diagnostics))
        menu.addItem(.separator())
        settingsItem = add("Impostazioni…", #selector(settings))
        loginItem = add("Apri utility al login", #selector(toggleLogin))
        _ = add("Esci", #selector(quit), "q")
        item.menu = menu
        let tick = Timer(timeInterval: 3, repeats: true) { [weak self] _ in self?.poll() }
        RunLoop.main.add(tick, forMode: .common)
        timer = tick
        updateMenu()
    }

    private func add(_ title: String, _ action: Selector, _ key: String = "") -> NSMenuItem {
        let row = NSMenuItem(title: title, action: action, keyEquivalent: key)
        row.target = self
        menu.addItem(row)
        return row
    }

    private func transition(_ next: TunnelState, _ message: String = "") {
        if next != state || message != note {
            let time = DateFormatter.localizedString(from: Date(), dateStyle: .none, timeStyle: .medium)
            history.append("\(time)  \(next.rawValue)\(message.isEmpty ? "" : " — " + message)")
            history = Array(history.suffix(40))
        }
        state = next
        note = message
        updateMenu()
    }

    private func updateMenu() {
        let symbols: [TunnelState: String] = [
            .connected: "circle.fill", .starting: "circle.dotted", .stopping: "circle.dotted",
            .disconnected: "circle", .degraded: "exclamationmark.triangle", .failed: "xmark.circle"
        ]
        let color: NSColor = state == .connected ? .systemGreen :
            state == .failed ? .systemRed :
            (state == .starting || state == .stopping || state == .degraded) ? .systemOrange : .secondaryLabelColor
        item.button?.image = NSImage(systemSymbolName: symbols[state]!, accessibilityDescription: state.rawValue)
        item.button?.contentTintColor = color
        item.button?.toolTip = "Pausio Tunnel — " + state.rawValue
        heading.title = "Pausio Tunnel · " + state.rawValue
        if let started {
            let elapsed = max(0, Int(Date().timeIntervalSince(started)))
            detail.title = "\(config.profile) · attivo da \(elapsed / 60) min"
        } else {
            detail.title = "Profilo: " + config.profile
        }
        detail.toolTip = note.isEmpty ? nil : note
        connectItem.title = process == nil ? "Connetti" : "Disconnetti"
        connectItem.isEnabled = state != .stopping && !quitting
        restartItem.isEnabled = process != nil && state != .stopping && !quitting
        settingsItem.isEnabled = process == nil && !quitting
        dashboardItem.isEnabled = currentBase != nil && state != .stopping
        loginItem.state = SMAppService.mainApp.status == .enabled ? .on : .off
    }

    @objc private func toggle() { process == nil ? start() : stop() }

    private func start() {
        guard process == nil, !quitting else { return }
        guard config.valid else {
            transition(.failed, "Configura il percorso del client e il profilo.")
            settings()
            return
        }
        let key: String?
        do { key = try RuntimeKey.read(config.profile) }
        catch { transition(.failed, "Keychain non accessibile. Controlla Impostazioni."); return }

        let directory = FileManager.default.temporaryDirectory.appendingPathComponent("pausio-tunnel-" + UUID().uuidString)
        do {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false,
                                                   attributes: [.posixPermissions: 0o700])
        } catch { transition(.failed, "Impossibile creare lo spazio temporaneo."); return }
        guard let executable = Bundle.main.executableURL else {
            try? FileManager.default.removeItem(at: directory)
            transition(.failed, "Applicazione non valida.")
            return
        }
        let child = Process()
        let pipe = Pipe()
        child.executableURL = executable
        child.arguments = ["--worker", config.binary, config.profile, directory.appendingPathComponent("health.url").path]
        child.environment = config.environment(key: key)
        child.standardInput = pipe
        child.standardOutput = FileHandle.nullDevice
        child.standardError = FileHandle.nullDevice
        child.terminationHandler = { [weak self] finished in
            DispatchQueue.main.async { self?.finished(finished) }
        }
        generation = UUID()
        runDirectory = directory
        control = pipe.fileHandleForWriting
        do {
            try child.run()
            process = child
            started = Date()
            transition(.starting)
        } catch {
            try? control?.close()
            control = nil
            try? FileManager.default.removeItem(at: directory)
            runDirectory = nil
            transition(.failed, "Impossibile avviare il client.")
        }
    }

    private func stop() {
        guard process != nil else { return }
        transition(.stopping)
        currentBase = nil
        generation = UUID()
        inFlight = false
        try? control?.close()
        control = nil
    }

    @objc private func restart() {
        guard process != nil, state != .stopping else { return }
        restartPending = true
        stop()
    }

    private func finished(_ child: Process) {
        guard process === child else { return }
        let expected = state == .stopping
        process = nil
        try? control?.close()
        control = nil
        if let directory = runDirectory { try? FileManager.default.removeItem(at: directory) }
        runDirectory = nil
        currentBase = nil
        started = nil
        generation = UUID()
        inFlight = false
        let restart = restartPending
        restartPending = false
        if expected { transition(.disconnected) }
        else if child.terminationStatus == 75 { transition(.failed, "Un altro Pausio Tunnel è già attivo.") }
        else { transition(.failed, "Client terminato (codice \(child.terminationStatus)). Verifica profilo e credenziale.") }
        if quitting { NSApplication.shared.reply(toApplicationShouldTerminate: true) }
        else if restart { start() }
    }

    private func poll() {
        updateMenu()
        guard process?.isRunning == true, state != .stopping, !inFlight,
              let directory = runDirectory else { return }
        let urlFile = directory.appendingPathComponent("health.url")
        guard let attrs = try? urlFile.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey, .isSymbolicLinkKey]),
              attrs.isRegularFile == true, attrs.isSymbolicLink != true, (attrs.fileSize ?? 1000) <= 128,
              let value = try? String(contentsOf: urlFile, encoding: .utf8),
              let base = TunnelHealth.localBase(value) else {
            currentBase = nil
            if let started, Date().timeIntervalSince(started) > 15 {
                transition(.degraded, "Health URL non disponibile. Controlla il profilo o aggiorna tunnel-client.")
            }
            return
        }
        currentBase = base
        inFlight = true
        let epoch = generation
        HealthProbe().get(base) { [weak self] bytes in
            DispatchQueue.main.async {
                guard let self, self.generation == epoch, self.process?.isRunning == true else { return }
                self.inFlight = false
                let status = bytes.map { TunnelHealth.assess($0) } ?? .degraded
                if status == .connected { self.transition(.connected) }
                else if let started = self.started, Date().timeIntervalSince(started) < 15, self.state == .starting {
                    self.transition(.starting)
                } else {
                    self.transition(.degraded, "Polling o readiness non confermati. Apri i log ufficiali.")
                }
            }
        }
    }

    @objc private func dashboard() {
        guard let base = currentBase, state != .stopping,
              let url = URL(string: base.absoluteString + "/ui#logs") else { return }
        NSWorkspace.shared.open(url)
    }

    @objc private func diagnostics() {
        let alert = NSAlert()
        alert.messageText = state.rawValue
        alert.informativeText = note.isEmpty ? "Eventi locali della sessione. Nessuna credenziale o log grezzo conservato." : note
        let field = NSTextField(wrappingLabelWithString: history.suffix(12).joined(separator: "\n"))
        field.frame = NSRect(x: 0, y: 0, width: 440, height: 190)
        alert.accessoryView = field
        alert.addButton(withTitle: "Chiudi")
        NSApp.activate(ignoringOtherApps: true)
        alert.runModal()
    }

    @objc private func settings() {
        guard process == nil else { return }
        let binary = NSTextField(string: config.binary)
        let profile = NSTextField(string: config.profile)
        let key = NSSecureTextField(string: "")
        key.placeholderString = "Lascia vuoto per mantenere la chiave"
        let remove = NSButton(checkboxWithTitle: "Rimuovi la chiave salvata del profilo inserito", target: nil, action: nil)
        let fields = NSStackView(views: [
            NSTextField(labelWithString: "Percorso assoluto di tunnel-client"), binary,
            NSTextField(labelWithString: "Profilo locale già configurato"), profile,
            NSTextField(labelWithString: "Runtime API key (facoltativa, Keychain)"), key, remove
        ])
        fields.orientation = .vertical
        fields.alignment = .leading
        fields.spacing = 6
        fields.frame = NSRect(x: 0, y: 0, width: 445, height: 170)
        for field in [binary, profile, key] { field.widthAnchor.constraint(equalToConstant: 440).isActive = true }
        let alert = NSAlert()
        alert.messageText = "Impostazioni Pausio Tunnel"
        alert.informativeText = "Usa un profilo del client ufficiale già configurato per MCP stdio. Arresta prima eventuali tunnel avviati da terminale."
        alert.accessoryView = fields
        alert.addButton(withTitle: "Salva")
        alert.addButton(withTitle: "Annulla")
        NSApp.activate(ignoringOtherApps: true)
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        let candidate = TunnelConfig(binary: binary.stringValue, profile: profile.stringValue)
        guard candidate.valid else { transition(.failed, "Percorso eseguibile o nome profilo non valido."); return }
        do {
            if remove.state == .on { try RuntimeKey.remove(candidate.profile) }
            else if !key.stringValue.isEmpty { try RuntimeKey.save(key.stringValue, profile: candidate.profile) }
        } catch { transition(.failed, "Impossibile aggiornare il Keychain."); return }
        defaults.set(candidate.binary, forKey: "binary")
        defaults.set(candidate.profile, forKey: "profile")
        transition(.disconnected)
    }

    @objc private func toggleLogin() {
        do {
            if SMAppService.mainApp.status == .enabled { try SMAppService.mainApp.unregister() }
            else if SMAppService.mainApp.status == .requiresApproval { SMAppService.openSystemSettingsLoginItems() }
            else { try SMAppService.mainApp.register() }
        } catch {
            let alert = NSAlert()
            alert.messageText = "Impossibile aggiornare gli elementi login"
            alert.informativeText = "Verifica Impostazioni di Sistema → Generali → Elementi login."
            alert.runModal()
        }
        updateMenu()
    }

    @objc private func quit() { NSApplication.shared.terminate(nil) }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard process != nil else { return .terminateNow }
        quitting = true
        restartPending = false
        stop()
        return .terminateLater
    }
}

if CommandLine.arguments.dropFirst().first == "--worker" {
    exit(TunnelWorker.run(Array(CommandLine.arguments.dropFirst(2))))
}
let application = NSApplication.shared
let delegate = TunnelMenu()
application.setActivationPolicy(.accessory)
application.delegate = delegate
application.run()
