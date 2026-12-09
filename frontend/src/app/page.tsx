import { HealthStatus } from "@/components/health-status";

const FOUNDATIONS = [
  {
    title: "Modular FastAPI Backend",
    description:
      "Separates API transport, deterministic services, and SQLAlchemy 2.x / Alembic persistence.",
  },
  {
    title: "PostgreSQL + pgvector",
    description:
      "Containerized relational and vector-ready storage configured with Docker Compose health checks.",
  },
  {
    title: "Academic NIFTY 50 Scope",
    description:
      "Designed for deterministic financial risk analysis and compliant free/educational data adapters.",
  },
];

export default function HomePage() {
  return (
    <main className="mx-auto flex min-h-screen max-w-4xl flex-col justify-center px-6 py-16">
      <div className="space-y-4">
        <span className="inline-flex items-center rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-300">
          Milestone 0 · Project Foundation
        </span>
        <h1 className="text-4xl font-semibold tracking-tight text-white sm:text-5xl">
          FinSentinel
        </h1>
        <p className="max-w-2xl text-base leading-relaxed text-slate-300">
          Academic multi-agent financial research and deterministic portfolio
          risk analysis platform focused initially on NIFTY 50 equities.
        </p>
      </div>

      <section className="mt-10 grid gap-4 sm:grid-cols-3">
        {FOUNDATIONS.map((item) => (
          <div
            key={item.title}
            className="rounded-lg border border-slate-800 bg-slate-900/50 p-5"
          >
            <h2 className="text-sm font-semibold text-white">{item.title}</h2>
            <p className="mt-2 text-xs leading-relaxed text-slate-400">
              {item.description}
            </p>
          </div>
        ))}
      </section>

      <section className="mt-8">
        <HealthStatus />
      </section>
    </main>
  );
}
