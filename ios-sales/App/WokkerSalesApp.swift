import SwiftUI

@main
@MainActor
struct WokkerSalesApp: App {
    @StateObject private var model = SalesModel()
    var body: some Scene {
        WindowGroup {
            Group {
                if model.hasSession { PlanView(model: model) }
                else { LoginView(model: model) }
            }
            .tint(Color(red: 0.72, green: 0.07, blue: 0.15))
        }
    }
}

@MainActor
private struct LoginView: View {
    @ObservedObject var model: SalesModel
    @State private var login = ""
    @State private var password = ""
    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Логин Sales", text: $login)
                        .textContentType(.username).textInputAutocapitalization(.never).autocorrectionDisabled()
                    SecureField("Пароль", text: $password)
                        .textContentType(.password)
                    Button(model.loading ? "Входим…" : "Войти", action: submit)
                        .disabled(model.loading || login.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || password.isEmpty)
                } footer: {
                    if let notice = model.notice { Text(notice).foregroundStyle(.red) }
                    else { Text("Вход доступен только сотрудникам с правами Sales.") }
                }
            }
            .onSubmit { if !model.loading && !login.isEmpty && !password.isEmpty { submit() } }
            .navigationTitle("W|Sales")
        }
    }

    private func submit() {
        let name = login.trimmingCharacters(in: .whitespacesAndNewlines)
        let secret = password
        password = ""
        Task { await model.signIn(login: name, password: secret) }
    }
}

@MainActor
private struct PlanView: View {
    @ObservedObject var model: SalesModel
    @State private var channel: SalesChannel = .all
    @State private var day: DayChoice = .today
    @State private var showingSignOut = false
    @State private var retry = 0

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Picker("Период", selection: $day) {
                        ForEach(DayChoice.allCases) { Text($0.rawValue).tag($0) }
                    }.pickerStyle(.segmented)
                    Picker("Вид плана", selection: $channel) {
                        ForEach(SalesChannel.allCases) { Text($0.title).tag($0) }
                    }.pickerStyle(.segmented)
                }
                if model.loading {
                    ProgressView("Загружаем данные Sales…")
                } else if let notice = model.notice {
                    Section {
                        Text(notice)
                        Button("Повторить") { retry += 1 }
                    }
                } else if let result = model.result, model.resultChannel == channel,
                          result.dateFrom == day.serverDate() {
                    Section {
                        if channel == .hall && !result.hallConfigured {
                            Text("Каналы зала не настроены в Sales.").foregroundStyle(.secondary)
                        } else if result.restaurants.isEmpty {
                            Text("Нет доступных ресторанов за выбранную дату.").foregroundStyle(.secondary)
                        } else {
                            ForEach(result.restaurants) { row in
                                NavigationLink {
                                    detail(row, today: result.intraday)
                                } label: { summary(row, today: result.intraday) }
                            }
                        }
                    } header: {
                        Text(result.intraday ? "План к последнему снимку iiko" : "Итог дня")
                    }
                }
            }
            .listStyle(.insetGrouped)
            .navigationTitle("Рестораны")
            .toolbar { ToolbarItem(placement: .navigationBarTrailing) {
                Button("Выйти") { showingSignOut = true }
            } }
            .confirmationDialog("Выйти из Sales?", isPresented: $showingSignOut, titleVisibility: .visible) {
                Button("Выйти", role: .destructive) { Task { await model.signOut() } }
                Button("Отмена", role: .cancel) {}
            }
            .task(id: "\(channel.rawValue):\(day.serverDate()):\(retry)") {
                await model.load(channel: channel, choice: day)
            }
            .refreshable { await model.load(channel: channel, choice: day) }
        }
    }

    private func summary(_ row: RestaurantPlan, today: Bool) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(alignment: .firstTextBaseline) {
                Text(row.name).font(.headline)
                Spacer(minLength: 8)
                Text(money(today ? (row.pace?.actual ?? row.actual) : row.actual))
                    .font(.subheadline.monospacedDigit()).foregroundStyle(.primary)
            }
            if today, let pace = row.pace, let delta = pace.difference, let plan = pace.planToNow,
               let fact = pace.actual {
                Text(delta == 0 ? "По плану" : (delta > 0 ? "Опережает на " : "Отстаёт на ") + money(delta > 0 ? delta : -delta))
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(delta < 0 ? Color.red : Color.green)
                ProgressView(value: max(0, min(1, NSDecimalNumber(decimal: fact / plan).doubleValue)))
            } else if today {
                Text(paceStatus(row)).font(.footnote).foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 4)
    }

    private func detail(_ row: RestaurantPlan, today: Bool) -> some View {
        List {
            Section(today ? "План и факт к этому времени" : "План и факт за день") {
                LabeledContent("План на день", value: money(row.plan))
                if today {
                    LabeledContent("План к этому времени", value: money(row.pace?.planToNow))
                    LabeledContent("Факт на ту же минуту", value: money(row.pace?.actual))
                    if row.pace?.actual == nil && row.actual != nil {
                        LabeledContent("Выручка за сегодня", value: money(row.actual))
                    }
                    if let stamp = row.pace?.asOf { LabeledContent("Снимок iiko", value: stamp + " МСК") }
                    if row.pace?.difference == nil { Text(paceStatus(row)).foregroundStyle(.secondary) }
                } else {
                    LabeledContent("Факт", value: money(row.actual))
                }
            }
            if today, let hourly = row.pace?.hourlyPlan, hourly.count == 24 {
                Section("План по часам") {
                    ForEach(Array(hourly.indices), id: \.self) { hour in
                        LabeledContent(String(format: "%02d:00", hour), value: money(hourly[hour]))
                    }
                }
            }
        }
        .navigationTitle(row.name)
    }

    private func paceStatus(_ row: RestaurantPlan) -> String {
        guard let plan = row.plan else { return "План не задан" }
        guard plan > 0 else { return "План равен нулю" }
        guard let pace = row.pace else { return "Темп плана недоступен" }
        guard pace.historyDays >= 2 else { return "История: \(pace.historyDays) из 3 · нужно 2" }
        if pace.asOf == nil || pace.actual == nil { return "Нет снимка iiko на сегодня" }
        return "Темп пока не рассчитан"
    }

    private func money(_ amount: Decimal?) -> String {
        guard let amount else { return "—" }
        return amount.formatted(.currency(code: "RUB").locale(Locale(identifier: "ru_RU"))
            .precision(.fractionLength(0)))
    }
}
