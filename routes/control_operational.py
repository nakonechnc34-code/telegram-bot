"""Operational 3.0 presentation data. No writes or external services."""
from collections import Counter


def _iso(value):
    return value.isoformat() if value is not None else None


def _score(value):
    return float(value) if value is not None else None


def build_report(row, definition, sections, history, tasks, generated_at):
    """Build from a consistent database snapshot and existing scoring rules.

    Task rows must already be authorized. Missing task data never means resolved.
    History is newest-first, including the report's check.
    """
    score = _score(row["score"])
    trend = [{"completed_at": _iso(h["completed_at"]), "score": _score(h["score"])}
             for h in reversed(history)]
    previous = trend[-2]["score"] if len(trend) >= 2 else None
    delta = round(score - previous, 2) if score is not None and previous is not None else None
    violations = []
    summary = {k: sum(s[k] for s in sections) for k in
               ("earned", "possible", "passed", "failed", "excluded",
                "evidence", "unanswered", "unknown")}
    task_map = {t["question_key"]: t for t in tasks}
    for section in sections:
        for item in section["items"]:
            if item["status"] != "failed":
                continue
            t = task_map.get(item["key"])
            correction = None
            if t:
                correction = {"id": str(t["id"]), "status": t["status"],
                              "due_at": _iso(t["due_at"]), "overdue": bool(t["overdue"]),
                              "after_photo_ids": list(t["after_photo_ids"])}
            violations.append({"key": item["key"], "section": section["title"],
                               "text": item["text"], "comment": item["comment"],
                               "critical": item["critical"], "weight": item["weight"],
                               "before_photo_id": item["photo_id"], "correction": correction})
    violations.sort(key=lambda v: (not v["critical"], -v["weight"]))
    statuses = Counter(v["correction"]["status"] for v in violations if v["correction"])
    assessed = [s for s in sections if s["score"] is not None]
    weakest = min(assessed, key=lambda s: s["score"]) if assessed else None
    messages = [("Итоговая оценка: " + str(score).replace(".", ",") + "%.")
                if score is not None else "Итоговая оценка отсутствует."]
    if delta is not None:
        messages.append(f"Изменение к предыдущей сопоставимой проверке: {delta:+.2f} п.п.".replace(".", ",", 1))
    messages.append(f"Нарушений: {len(violations)}; критических: {sum(v['critical'] for v in violations)}.")
    if weakest:
        messages.append(f"Минимальная оценка раздела: {weakest['title']} ({weakest['score']:g}%).")
    overdue = sum(bool(v["correction"] and v["correction"]["overdue"]) for v in violations)
    if statuses:
        messages.append(f"Просрочено доступных задач: {overdue}.")
    if len(task_map) < len(violations):
        messages.append("Часть сведений об устранении недоступна или отсутствует.")
    return {
        "schema_version": "operational-3.0",
        "id": str(row["id"]), "restaurant_name": row["restaurant_name"],
        "title": definition["title"], "template_version": row["version"],
        "completed_at": _iso(row["completed_at"]), "generated_at": _iso(generated_at),
        "due_at": _iso(row["due_at"]), "score": score, "previous_score": previous,
        "delta_pp": delta, "history": trend, "history_basis": "same_template_version",
        "sections": sections, "summary": summary, "violations": violations,
        "critical_count": sum(v["critical"] for v in violations),
        "photo_count": sum(item["photo_id"] is not None for s in sections for item in s["items"]),
        "corrections": {"statuses": dict(statuses), "overdue": overdue,
                        "unavailable": sum(v["correction"] is None for v in violations)},
        "management_summary": " ".join(messages),
        "network_comparison": None, "repeat_analysis": None,
        "auditor_identity": "hidden",
    }
