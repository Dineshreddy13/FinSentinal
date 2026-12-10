"use server";

import { revalidatePath } from "next/cache";

import {
  BackendApiError,
  createPortfolioApi,
  deletePortfolioApi,
  updatePortfolioApi,
} from "@/lib/api";
import type { HoldingInputDTO, PortfolioDetailResponse } from "@/lib/types";

export type ActionResult<T> =
  | { ok: true; data: T }
  | { ok: false; error: string };

export async function createPortfolioAction(input: {
  name: string;
  description: string | null;
  holdings: HoldingInputDTO[];
}): Promise<ActionResult<PortfolioDetailResponse>> {
  try {
    const created = await createPortfolioApi(input);
    revalidatePath("/portfolios");
    return { ok: true, data: created };
  } catch (err) {
    return {
      ok: false,
      error: err instanceof BackendApiError ? err.message : "Failed to create portfolio.",
    };
  }
}

export async function updatePortfolioAction(
  portfolioId: number,
  input: {
    name: string;
    description: string | null;
    holdings: HoldingInputDTO[];
  }
): Promise<ActionResult<PortfolioDetailResponse>> {
  try {
    const updated = await updatePortfolioApi(portfolioId, input);
    revalidatePath("/portfolios");
    revalidatePath(`/portfolios/${portfolioId}`);
    revalidatePath(`/portfolios/${portfolioId}/edit`);
    return { ok: true, data: updated };
  } catch (err) {
    return {
      ok: false,
      error: err instanceof BackendApiError ? err.message : "Failed to update portfolio.",
    };
  }
}

export async function deletePortfolioAction(portfolioId: number): Promise<ActionResult<null>> {
  try {
    await deletePortfolioApi(portfolioId);
    revalidatePath("/portfolios");
    revalidatePath(`/portfolios/${portfolioId}`);
    return { ok: true, data: null };
  } catch (err) {
    return {
      ok: false,
      error: err instanceof BackendApiError ? err.message : "Failed to delete portfolio.",
    };
  }
}
