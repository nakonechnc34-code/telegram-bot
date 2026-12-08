import Foundation
import Security
import SwiftUI

enum SalesChannel: String, CaseIterable, Identifiable {
    case all, hall
    var id: String { rawValue }
    var title: String { self == .all ? "Все каналы" : "Зал" }
}

struct PlanResponse: Decodable {
    let dateFrom, dateTo: String
    let days: Int
    let hallConfigured, intraday: Bool
    let restaurants: [RestaurantPlan]
}

struct RestaurantPlan: Decodable, Identifiable {
    let key, name: String
    let plan, actual: Decimal?
    let planDays, actualDays: Int
    let pace: Pace?
    var id: String { key }
}

struct Pace: Decodable {
    let historyDays: Int
    let planToNow, actual: Decimal?
    let asOf: String?
    let hourlyPlan: [Decimal]?

    var difference: Decimal? {
        guard historyDays >= 2, asOf != nil, let planToNow, planToNow > 0,
              let actual else { return nil }
        return actual - planToNow
    }
}

private struct Envelope<Value: Decodable>: Decodable {
    let success: Bool
    let data: Value?
}
private struct LoginResponse: Decodable { let success: Bool; let token: String? }
private struct LogoutResponse: Decodable { let success: Bool }

enum SalesError: Error { case http(Int), invalidResponse, storage }

private final class NoRedirects: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

struct SalesAPI {
    private enum Route: String { case login, logout, plans }
    private static let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.httpShouldSetCookies = false
        config.httpCookieStorage = nil
        config.urlCache = nil
        config.timeoutIntervalForRequest = 18
        config.timeoutIntervalForResource = 30
        return URLSession(configuration: config, delegate: NoRedirects(), delegateQueue: nil)
    }()

    private func post<Value: Decodable>(_ route: Route, token: String?,
                                       body: [String: Any]) async throws -> Value {
        guard let url = URL(string: "https://wokkeruser.ru/api/sales/" + route.rawValue) else {
            throw SalesError.invalidResponse
        }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let token { request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization") }
        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (data, response) = try await Self.session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw SalesError.invalidResponse }
        guard http.statusCode == 200 else { throw SalesError.http(http.statusCode) }
        guard data.count <= 8_388_608 else { throw SalesError.invalidResponse }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(Value.self, from: data)
    }

    func login(_ login: String, _ password: String) async throws -> String {
        let result: LoginResponse = try await post(.login, token: nil, body: ["login": login, "password": password])
        guard result.success, let token = result.token, !token.isEmpty else { throw SalesError.invalidResponse }
        return token
    }

    func logout(_ token: String) async throws {
        let result: LogoutResponse = try await post(.logout, token: token, body: [:])
        guard result.success else { throw SalesError.invalidResponse }
    }

    func plans(token: String, channel: SalesChannel, day: String) async throws -> PlanResponse {
        let reply: Envelope<PlanResponse> = try await post(.plans, token: token, body: [
            "action": "get", "channel": channel.rawValue, "date_from": day, "date_to": day,
            "restaurant_keys": NSNull()
        ])
        guard reply.success, let data = reply.data, data.days == 1,
              data.dateFrom == day, data.dateTo == day else { throw SalesError.invalidResponse }
        return data
    }
}

enum SessionVault {
    private static let signedOutKey = "sales.session.explicitlyCleared"
    static let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "ru.wokker.sales.authentication",
        kSecAttrAccount as String: "session"
    ]

    static func read() -> String? {
        guard !UserDefaults.standard.bool(forKey: signedOutKey) else { return nil }
        var request = query
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(request as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func write(_ token: String) throws {
        let changes: [String: Any] = [kSecValueData as String: Data(token.utf8)]
        let result = SecItemUpdate(query as CFDictionary, changes as CFDictionary)
        if result == errSecSuccess {
            UserDefaults.standard.removeObject(forKey: signedOutKey)
            return
        }
        guard result == errSecItemNotFound else { throw SalesError.storage }
        var item = query.merging(changes) { _, rhs in rhs }
        item[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        guard SecItemAdd(item as CFDictionary, nil) == errSecSuccess else { throw SalesError.storage }
        UserDefaults.standard.removeObject(forKey: signedOutKey)
    }

    static func clear() throws {
        UserDefaults.standard.set(true, forKey: signedOutKey)
        let result = SecItemDelete(query as CFDictionary)
        guard [errSecSuccess, errSecItemNotFound].contains(result) else { throw SalesError.storage }
    }
}

enum DayChoice: String, CaseIterable, Identifiable {
    case today = "Сегодня", yesterday = "Вчера"
    var id: String { rawValue }
    func serverDate(at now: Date = Date()) -> String {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Europe/Moscow") ?? .gmt
        let date = self == .today ? now : (calendar.date(byAdding: .day, value: -1, to: now) ?? now)
        let components = calendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", components.year ?? 0, components.month ?? 0, components.day ?? 0)
    }
}

@MainActor
final class SalesModel: ObservableObject {
    @Published private(set) var hasSession = false
    @Published private(set) var result: PlanResponse?
    @Published private(set) var resultChannel: SalesChannel?
    @Published private(set) var loading = false
    @Published private(set) var notice: String?
    private var token: String? = SessionVault.read()
    private var revision = 0
    private let api = SalesAPI()
    init() { hasSession = token != nil }

    func signIn(login: String, password: String) async {
        guard !loading, token == nil else { return }
        revision += 1
        loading = true
        notice = nil
        defer { loading = false }
        do {
            let newToken = try await api.login(login, password)
            do { try SessionVault.write(newToken) }
            catch {
                try? await api.logout(newToken)
                throw error
            }
            token = newToken
            hasSession = true
        } catch { notice = message(error, login: true) }
    }

    func signOut() async {
        guard let oldToken = token else { return }
        revision += 1
        token = nil
        result = nil
        loading = false
        notice = nil
        do { try SessionVault.clear() }
        catch { notice = "Не удалось удалить сохранённый вход. Сервер завершит сеанс, если сеть доступна." }
        hasSession = false
        let logoutRevision = revision
        do { try await api.logout(oldToken) }
        catch {
            if revision == logoutRevision && token == nil {
                notice = (notice.map { $0 + " " } ?? "") + "Не удалось подтвердить выход на сервере."
            }
        }
    }

    func load(channel: SalesChannel, choice: DayChoice) async {
        guard let token else { return }
        revision += 1
        let current = revision
        loading = true
        result = nil
        notice = nil
        defer { if current == revision { loading = false } }
        do {
            let loaded = try await api.plans(token: token, channel: channel, day: choice.serverDate())
            guard current == revision, !Task.isCancelled else { return }
            resultChannel = channel
            result = loaded
        } catch {
            guard current == revision, !Task.isCancelled else { return }
            if case SalesError.http(let code) = error, code == 401 || code == 403 {
                do { try SessionVault.clear() }
                catch { notice = "Не удалось удалить сохранённый вход. " }
                self.token = nil
                self.hasSession = false
                notice = (notice ?? "") + message(error, login: false)
            } else { notice = message(error, login: false) }
        }
    }

    private func message(_ error: Error, login: Bool) -> String {
        switch error {
        case SalesError.http(401): return login ? "Неверный логин или пароль." : "Сеанс закончился. Войди снова."
        case SalesError.http(403): return "Доступ к Sales не назначен."
        case SalesError.http(429): return "Слишком много запросов. Попробуй позже."
        case SalesError.storage: return "Не удалось сохранить вход на iPhone."
        case is URLError: return "Нет связи с Sales. Проверь интернет и повтори."
        default: return "Sales не смог загрузить данные. Попробуй ещё раз."
        }
    }
}
