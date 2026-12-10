import Link from "next/link";
import { notFound } from "next/navigation";

import { DeletePortfolioButton } from "@/components/portfolios/DeletePortfolioButton";
import { PortfolioBuilderForm } from "@/components/portfolios/PortfolioBuilderForm";
import { PageHeader } from "@/components/ui/PageHeader";
import { ErrorState } from "@/components/ui/StatePanels";
import {
  BackendApiError,
  getHoldableEntities,
  getPortfolioDetail,
} from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function EditPortfolioPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const portfolioId = Number(id);
  if (!Number.isInteger(portfolioId) || portfolioId < 1) {
    notFound();
  }

  let portfolio;
  let entities;
  try {
    [portfolio, entities] = await Promise.all([
      getPortfolioDetail(portfolioId),
      getHoldableEntities(),
    ]);
  } catch (err) {
    const message =
      err instanceof BackendApiError ? err.message : "Failed to load portfolio editor.";
    return (
      <div className="space-y-6">
        <Link href="/portfolios" className="text-xs font-medium text-[#1E3A5F] hover:underline">
          &larr; Back to Portfolios
        </Link>
        <ErrorState message={message} />
      </div>
    );
  }

  if (!portfolio) {
    notFound();
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Link
          href={`/portfolios/${portfolio.id}`}
          className="text-xs font-medium text-[#1E3A5F] hover:underline"
        >
          &larr; Back to Exposure Dashboard
        </Link>
        <DeletePortfolioButton
          portfolioId={portfolio.id}
          portfolioName={portfolio.name}
        />
      </div>

      <PageHeader
        eyebrow={`Edit Portfolio #${portfolio.id}`}
        title={portfolio.name}
        description="Modify portfolio metadata or atomically add, remove, and rebalance holdings while preserving 100.00% total weight."
      />

      <PortfolioBuilderForm entities={entities} existingPortfolio={portfolio} />
    </div>
  );
}
