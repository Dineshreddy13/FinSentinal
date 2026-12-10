import Link from "next/link";

import { PortfolioBuilderForm } from "@/components/portfolios/PortfolioBuilderForm";
import { PageHeader } from "@/components/ui/PageHeader";
import { ErrorState } from "@/components/ui/StatePanels";
import { BackendApiError, getHoldableEntities } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function NewPortfolioPage() {
  let entities;
  try {
    entities = await getHoldableEntities();
  } catch (err) {
    const message =
      err instanceof BackendApiError ? err.message : "Failed to load canonical companies.";
    return (
      <div className="space-y-6">
        <Link href="/portfolios" className="text-xs font-medium text-[#1E3A5F] hover:underline">
          &larr; Back to Portfolios
        </Link>
        <ErrorState message={message} />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <Link href="/portfolios" className="text-xs font-medium text-[#1E3A5F] hover:underline">
          &larr; Back to Portfolios
        </Link>
      </div>

      <PageHeader
        eyebrow="Create Portfolio"
        title="New Weighted NIFTY 50 Portfolio"
        description="Assign positive allocation percentages totaling 100.00% (±0.01%) across unique canonical entities."
      />

      <PortfolioBuilderForm entities={entities} />
    </div>
  );
}
