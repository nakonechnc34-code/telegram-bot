"""Operational 3.0 presentation data. No writes or external services."""
from collections import Counter


def report_url(check_id):
    """Canonical HTTPS link, never derived from Host, proxy headers or credentials."""
    if type(check_id) is not int or not 0 < check_id < 2**63:
        raise ValueError("invalid check id")
    return f"https://wokkeruser.ru/control/operational#id={check_id}"


def _iso(value):
    return value.isoformat() if value is not None else None


def _score(value):
    return float(value) if value is not None else None


def compare_network(row, definition, latest, section_builder):
    """One latest comparable audit per restaurant, as of the selected audit.
    Only aggregates leave this function, never other restaurants' raw answers.
    """
    import json
    scored = [float(entry["score"]) for entry in latest if entry["score"] is not None]
    own = _score(row["score"])
    average = round(sum(scored)/len(scored),2) if scored else None
    samples = [[] for _ in definition["sections"]]
    for entry in latest:
        if entry["score"] is None:
            continue
        answers = entry["answers"]
        if isinstance(answers,str):
            answers=json.loads(answers)
        for i, section in enumerate(section_builder(definition,answers or {},
                                                      dict.fromkeys(entry["photo_keys"] or [],"present"))):
            if section["score"] is not None:
                samples[i].append(section["score"])
    return {
        "basis":"latest_same_version_per_restaurant_90_days_as_of_check",
        "rank":1+sum(value>own for value in scored) if own is not None and scored else None,
        "scored_restaurants":len(scored),
        "checked_restaurants":len(latest),
        "average_score":average,
        "delta_pp":round(own-average,2) if own is not None and average is not None else None,
        "sections":[{"index":i,"average_score":round(sum(values)/len(values),2) if values else None,
                     "sample_count":len(values)} for i,values in enumerate(samples)],
    }


def compare_repeats(definition, sections, history, section_builder):
    """Compare only identical immutable checklist versions; look back at most four audits."""
    import json
    prior=[]
    for entry in history[1:5]:
        answers=entry["answers"]
        if isinstance(answers,str):
            answers=json.loads(answers)
        prior.append({item["key"]:item["status"]
                      for section in section_builder(definition,answers or {},
                            dict.fromkeys(entry["photo_keys"] or [],"present"))
                      for item in section["items"]})
    repeats={}
    for section in sections:
        for item in section["items"]:
            if item["status"]!="failed":
                continue
            key=item["key"]
            count=1
            previous=prior[0].get(key) if prior else None
            for audit in prior:
                if audit.get(key)!="failed":
                    break
                count+=1
            repeats[key]={"previous_failed":True if previous=="failed" else False if previous=="passed" else None,
                          "consecutive":count,
                          "lower_bound":bool(count==5 or (count<=len(prior) and
                              prior[count-1].get(key)!="passed")),
                          "prior_checks":len(prior)}
    return {"basis":"same_version_last_five_checks","items":repeats,
            "repeat_count":sum(v["previous_failed"] is True for v in repeats.values()) if prior else None}


def build_report(row, definition, sections, history, tasks, generated_at,
                 network_comparison=None, repeat_analysis=None, *, include_correction_summary=True):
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
                               "before_photo_id": item["photo_id"],
                               "before_photo_ids": item.get("photo_ids", [item["photo_id"]] if item["photo_id"] is not None else []), "correction": correction})
    for v in violations:
        v["repeat"] = repeat_analysis["items"].get(v["key"]) if repeat_analysis else None
    violations.sort(key=lambda v: (not v["critical"], not bool(v["repeat"] and v["repeat"]["previous_failed"]), -v["weight"]))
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
    if repeat_analysis and repeat_analysis["repeat_count"] is not None:
        messages.append(f"Повторных нарушений относительно прошлой сопоставимой проверки: {repeat_analysis['repeat_count']}.")
    if network_comparison and network_comparison["rank"] is not None:
        messages.append(f"Место среди сопоставимых ресторанов: {network_comparison['rank']} из {network_comparison['scored_restaurants']}.")
    overdue = sum(bool(v["correction"] and v["correction"]["overdue"]) for v in violations)
    if include_correction_summary:
        if statuses:
            messages.append(f"Просрочено доступных задач: {overdue}.")
        if len(task_map) < len(violations):
            messages.append("Часть сведений об устранении недоступна или отсутствует.")
    return {
        "schema_version": "operational-3.0",
        "id": str(row["id"]), "online_url": report_url(row["id"]), "restaurant_name": row["restaurant_name"],
        "title": definition["title"], "template_version": row["version"],
        "completed_at": _iso(row["completed_at"]), "generated_at": _iso(generated_at),
        "due_at": _iso(row["due_at"]), "score": score, "previous_score": previous,
        "delta_pp": delta, "history": trend, "history_basis": "same_template_version",
        "sections": sections, "summary": summary, "violations": violations,
        "critical_count": sum(v["critical"] for v in violations),
        "photo_count": sum(len(item.get("photo_ids", [item["photo_id"]] if item["photo_id"] is not None else [])) for s in sections for item in s["items"]),
        "corrections": {"statuses": dict(statuses), "overdue": overdue,
                        "unavailable": sum(v["correction"] is None for v in violations)},
        "management_summary": " ".join(messages),
        "network_comparison": network_comparison, "repeat_analysis": repeat_analysis,
        "auditor_identity": "hidden",
    }
