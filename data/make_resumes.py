"""Generate 100 fictional resumes into ../resumes (same output every run)."""
import random
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "resumes"

FAMILIES = {
    "Frontend Developer": (["React", "JavaScript", "TypeScript"], ["Redux", "Next.js", "CSS", "Jest", "Angular", "Vue", "Webpack", "GraphQL"]),
    "Java Backend Developer": (["Java", "Spring Boot", "SQL"], ["Microservices", "Kafka", "Hibernate", "Docker", "PostgreSQL", "Redis", "JUnit", "AWS"]),
    "Python Developer": (["Python", "SQL"], ["Django", "FastAPI", "Flask", "Docker", "PostgreSQL", "AWS", "pytest", "Celery"]),
    ".NET Developer": (["C#", "ASP.NET", "SQL Server"], ["Azure", "Entity Framework", "WPF", "Docker", "Web API", "Angular"]),
    "Full Stack Developer": (["JavaScript", "React", "Node.js"], ["TypeScript", "MongoDB", "Express", "Java", "Docker", "AWS", "SQL"]),
    "Data Engineer": (["Python", "SQL", "Spark"], ["Airflow", "Kafka", "Snowflake", "AWS", "dbt", "Hadoop"]),
    "DevOps Engineer": (["Docker", "Kubernetes", "Linux"], ["Terraform", "Jenkins", "AWS", "Azure", "Ansible", "Prometheus", "Python"]),
    "Mobile Developer": (["Flutter", "Dart"], ["Android", "Kotlin", "Swift", "React Native", "Firebase", "REST APIs"]),
}
FIRST = ["Aarav", "Diya", "Kiran", "Meera", "Rohan", "Sneha", "Arjun", "Nisha", "Vikram", "Pooja",
         "Rahul", "Anika", "Suresh", "Lakshmi", "Imran", "Fatima", "Joseph", "Maria", "Harish", "Divya"]
LAST = ["Rao", "Shetty", "Nair", "Iyer", "Sharma", "Khan", "Pinto", "Hegde", "Menon", "Gupta", "Bhat", "Reddy"]
COMPANIES = ["Bluefern Labs", "Kestrel Systems", "Nimbus Orchard Tech", "Quillstone Software",
             "Harbourlight Digital", "Tamarind Analytics", "Cobalt Meadow Solutions", "Saffron Grid"]
WORK = ["Built and maintained features using {a} and {b}.",
        "Reduced page or API response time by {n}% by tuning {a} code.",
        "Led a team of {t} engineers delivering a {a} platform.",
        "Wrote automated tests and code reviews for {a} services.",
        "Migrated a legacy module to {a}, working with {b}.",
        "Deployed releases and fixed production issues in {b}."]
DEGREES = ["B.E. Computer Science", "BCA", "MCA", "B.Tech Information Technology", "B.Sc Computer Science"]


def resume(name: str, title: str, years: int, skills: list[str], rng: random.Random) -> str:
    start = 2026 - years
    jobs = []
    spans = [(start, 2026)] if years < 4 else [(2026 - years // 2, 2026), (start, 2026 - years // 2)]
    for begin, end in spans:
        lines = rng.sample(WORK, 3)
        bullets = "\n".join(
            "- " + line.format(a=rng.choice(skills), b=rng.choice(skills),
                               n=rng.randint(15, 60), t=rng.randint(2, 8))
            for line in lines if years >= 5 or "Led a team" not in line)
        jobs.append(f"{title}, {rng.choice(COMPANIES)} ({begin} - {'Present' if end == 2026 else end})\n{bullets}")
    email = name.lower().replace(" ", ".") + "@example.com"
    return (f"{name}\n{title}\n{email}\nTotal experience: {years} years\n\n"
            f"SUMMARY\n{title} with {years} years of experience in {', '.join(skills[:3])}.\n\n"
            f"SKILLS\n{', '.join(skills)}\n\n"
            f"EXPERIENCE\n" + "\n\n".join(jobs) +
            f"\n\nEDUCATION\n{rng.choice(DEGREES)}, {start}\n")


def main() -> None:
    rng = random.Random(42)
    OUT.mkdir(exist_ok=True)
    # Two named candidates so "Why did John rank higher than Jane?" can be demonstrated.
    people = [("John Mathew", "Frontend Developer", 6, ["React", "JavaScript", "TypeScript", "Redux", "Next.js", "Jest"]),
              ("Jane Dsouza", "Frontend Developer", 3, ["React", "JavaScript", "CSS", "Vue"])]
    names = rng.sample([f"{f} {l}" for f in FIRST for l in LAST], 98)
    for i, name in enumerate(names):
        title = list(FAMILIES)[i % len(FAMILIES)]
        core, extra = FAMILIES[title]
        kept = [s for s in core if rng.random() > 0.1] or core[:1]
        people.append((name, title, rng.randint(1, 12), kept + rng.sample(extra, rng.randint(2, 5))))
    for i, person in enumerate(people, start=1):
        slug = person[0].lower().replace(" ", "_")
        (OUT / f"c{i:03d}_{slug}.txt").write_text(resume(*person, rng), encoding="utf-8")
    print(f"Wrote {len(people)} resumes to {OUT}")


if __name__ == "__main__":
    main()
