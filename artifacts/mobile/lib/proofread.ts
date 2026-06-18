import { api } from "./api";

export type ProofreadFieldResult = {
  original: string;
  corrected: string;
  changed: boolean;
};

export type ProofreadFieldsResponse = {
  fields: Record<string, ProofreadFieldResult>;
  any_changed: boolean;
};

export async function proofreadFields(
  fields: Record<string, string>,
): Promise<ProofreadFieldsResponse> {
  try {
    return await api.post<ProofreadFieldsResponse>("/api/ai/proofread", {
      fields,
    });
  } catch {
    // On any error fall back to "no changes" so the UI saves the original.
    const out: Record<string, ProofreadFieldResult> = {};
    for (const [k, v] of Object.entries(fields)) {
      out[k] = { original: v, corrected: v, changed: false };
    }
    return { fields: out, any_changed: false };
  }
}
