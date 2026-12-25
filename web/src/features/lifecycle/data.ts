import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useKeys } from "@/features/knowledge/data";
import { client, HOME, unwrap, type Schemas } from "@/lib/api";

export type Enquiry = Schemas["EnquiryOut"];
export type Wording = Schemas["NdaTemplateOut"];
export type Agreement = Schemas["NdaOut"];

export const SOURCES = ["website", "referral", "event", "call", "tender", "existing", "other"] as const;
export const LOSSES = ["price", "timing", "competitor", "no_answer", "not_a_fit", "duplicate", "other"] as const;

export function useEnquiries() {
  return useQuery({ queryKey: ["enquiries"], queryFn: ({ signal }) => unwrap(client.GET("/api/enquiries", { signal, ...HOME })) });
}

export function useWordings() {
  return useQuery({ queryKey: ["nda-wordings"], queryFn: ({ signal }) => unwrap(client.GET("/api/nda-templates", { signal, ...HOME })) });
}

/** A change in Swift's own organisation. A new client also shows up in the list of clients. */
export function useHomeChange<V>(change: (values: V) => Promise<unknown>, onDone: () => void) {
  const queries = useQueryClient();
  return useMutation({
    mutationFn: change,
    onSuccess: async () => {
      await Promise.all(["enquiries", "nda-wordings", "orgs"].map((k) => queries.invalidateQueries({ queryKey: [k] })));
      onDone();
    },
  });
}

export function useAgreements() {
  const key = useKeys();
  return useQuery({ queryKey: key("ndas"), queryFn: ({ signal }) => unwrap(client.GET("/api/ndas", { signal })) });
}

export function useAgreement(id: string) {
  const key = useKeys();
  return useQuery({
    queryKey: key("ndas", id),
    queryFn: ({ signal }) => unwrap(client.GET("/api/ndas/{nda_id}", { params: { path: { nda_id: id } }, signal })),
  });
}

export type Quotation = Schemas["QuotationOut"];
export type Order = Schemas["OrderOut"];

export function useQuotations() {
  const key = useKeys();
  return useQuery({ queryKey: key("quotations"), queryFn: ({ signal }) => unwrap(client.GET("/api/quotations", { signal })) });
}

export function useQuotation(id: string) {
  const key = useKeys();
  return useQuery({
    queryKey: key("quotations", id),
    queryFn: ({ signal }) => unwrap(client.GET("/api/quotations/{quotation_id}", { params: { path: { quotation_id: id } }, signal })),
  });
}
