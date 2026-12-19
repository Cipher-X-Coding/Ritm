"""One-time seed: registers the existing projects and their months (regenerates identical Excel files)."""
import os
import app as A

SEED = [
    {"name": "دکتر مرادپور", "slug": "DrMoradpour", "package": "pro", "contents": 16, "reels_between": 3, "recordings": 1,
     "months": [("01", "1405.09.13", "دکتر مرادپور"),
                ("02", "1405.10.13", "دکتر مرادپور")]},
    {"name": "بانک ویلا", "slug": "BankVilla", "package": "premium", "contents": 20, "reels_between": 3, "recordings": 2,
     "months": [("05", "1405.07.18", "بانک ویلا (اینستاگرام)"),
                ("06", "1405.08.22", "بانک ویلا"),
                ("07", "1405.09.22", "بانک ویلا")]},
    {"name": "شهمیر حبیبی (اینستاگرام)", "slug": "ShahmirHabibi", "package": "premium", "contents": 20, "reels_between": 3,
     "recordings": 1, "months": [("03", "1405.07.20", "شهمیر حبیبی (اینستاگرام)")]},
    {"name": "پرهام نعمتی", "slug": "ParhamNemati", "package": "pro", "contents": 16, "reels_between": 3, "recordings": 2,
     "months": [("03", "1405.08.28", "پرهام نعمتی")]},
]

if __name__ == "__main__":
    if os.path.exists(A.DATA):
        raise SystemExit("data/projects.json already exists — seed skipped.")
    db = {"settings": {"rule": "continuous"}, "projects": []}
    for k, s in enumerate(SEED):
        p = {"id": f"p{k + 1:02d}", "name": s["name"], "slug": s["slug"], "package": s["package"],
             "contents": s["contents"], "reels_between": s["reels_between"], "recordings": s["recordings"], "lead_days": 0,
             "months": [], "created": "1405-seed"}
        for month, start, name in s["months"]:
            A.generate(db, p, month, A.parse_jdate(start), name)
        db["projects"].append(p)
    A.save(db)
    print("seeded", len(db["projects"]), "projects")
