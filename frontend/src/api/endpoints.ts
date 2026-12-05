import { api } from "./client";
import type {
  ChatAnswer,
  ChatMessage,
  DemoAccount,
  DocumentStatusOut,
  DocumentSummary,
  Impact,
  MetaConfig,
  Overview,
  PageImage,
  Plan,
  Profile,
  Reminder,
  ReviewDoc,
  ReviewQueue,
  StartCallResponse,
  TokenResponse,
  User,
  VerificationQueueItem,
} from "./types";

export const authApi = {
  login: (email: string, password: string, totp_code?: string) =>
    api<TokenResponse>("/auth/login", { method: "POST", body: { email, password, totp_code }, auth: false }),
  register: (body: Record<string, unknown>) =>
    api<TokenResponse>("/auth/register", { method: "POST", body, auth: false }),
  logout: () => api<{ ok: boolean }>("/auth/logout", { method: "POST" }),
  me: () => api<Profile>("/auth/me"),
  grantConsent: (consent_type: string) =>
    api<{ ok: boolean }>("/auth/consents", { method: "POST", body: { consent_type } }),
  withdrawConsent: (consent_type: string) =>
    api<{ ok: boolean }>(`/auth/consents/${consent_type}`, { method: "DELETE" }),
  mfaEnroll: () => api<{ secret: string; provisioning_uri: string }>("/auth/mfa/enroll", { method: "POST" }),
  mfaVerify: (code: string) => api<{ ok: boolean }>("/auth/mfa/verify", { method: "POST", body: { code } }),
};

export const metaApi = {
  config: () => api<MetaConfig>("/meta/config", { auth: false }),
  demoAccounts: () =>
    api<{ accounts: DemoAccount[]; sample_document_status: string | null }>("/meta/demo-accounts", { auth: false }),
};

export const docsApi = {
  list: () => api<DocumentSummary[]>("/documents"),
  upload: (file: File, dischargeDate?: string) => {
    const form = new FormData();
    form.append("file", file);
    if (dischargeDate) form.append("discharge_date", dischargeDate);
    return api<DocumentSummary>("/documents", { method: "POST", form });
  },
  get: (id: string) => api<DocumentSummary>(`/documents/${id}`),
  status: (id: string) => api<DocumentStatusOut>(`/documents/${id}/status`),
  plan: (id: string) => api<Plan>(`/documents/${id}/plan`),
  page: (id: string, page: number) => api<PageImage>(`/documents/${id}/pages/${page}`),
  remove: (id: string) => api<{ ok: boolean }>(`/documents/${id}`, { method: "DELETE" }),
  reprocess: (id: string) => api<DocumentSummary>(`/documents/${id}/reprocess`, { method: "POST" }),
  overview: () => api<Overview>("/dashboard/overview"),
  reminders: (id: string) => api<Reminder[]>(`/documents/${id}/reminders`),
  impact: (id: string) => api<Impact>(`/documents/${id}/impact`),
};

export const chatApi = {
  ask: (docId: string, message: string) =>
    api<ChatAnswer>(`/documents/${docId}/chat`, { method: "POST", body: { message } }),
  history: (docId: string) => api<ChatMessage[]>(`/documents/${docId}/chat`),
};

export const reviewApi = {
  queue: () => api<{ documents: (DocumentSummary & { patient_name?: string })[] }>("/review/queue"),
  forDocument: (id: string) => api<ReviewQueue>(`/documents/${id}/review`),
  resolve: (
    flagId: string,
    body: { action: string; corrected_text?: string; corrected_fields?: Record<string, string>; comment?: string },
  ) => api<{ ok: boolean; remaining_flags: number; document_status: string }>(`/flags/${flagId}/resolve`, { method: "POST", body }),
  approve: (id: string) => api<ReviewDoc>(`/documents/${id}/approve`, { method: "POST" }),
  page: (id: string, page: number) => api<PageImage>(`/documents/${id}/pages/${page}/review`),
};

export const hospitalApi = {
  mine: () => api<{ hospitals: { id: string; name: string; verification_status: string; membership_role: string }[] }>("/hospitals/mine"),
  register: (body: Record<string, unknown>) => api<Record<string, unknown>>("/hospitals", { method: "POST", body }),
  documents: () => api<{ documents: Record<string, unknown>[] }>("/hospital/documents"),
  upload: (file: File, hospital_id: string, patient_name: string) => {
    const form = new FormData();
    form.append("file", file);
    form.append("hospital_id", hospital_id);
    form.append("patient_name", patient_name);
    return api<{ id: string; status: string }>("/hospital/documents", { method: "POST", form });
  },
  doctors: (hospitalId: string) => api<{ doctors: Record<string, unknown>[] }>(`/hospitals/${hospitalId}/doctors`),
  attest: (hospitalId: string, doctorId: string) =>
    api<{ ok: boolean }>(`/hospitals/${hospitalId}/doctors/${doctorId}/attest`, { method: "POST" }),
  submitVerification: (hospitalId: string) =>
    api<{ ok: boolean; status: string }>(`/hospitals/${hospitalId}/verification`, { method: "POST" }),
};

export const doctorApi = {
  me: () => api<Record<string, unknown>>("/doctors/me"),
  submitVerification: (body: Record<string, unknown>) =>
    api<{ ok: boolean }>("/doctors/me/verification", { method: "POST", body }),
};

export const adminApi = {
  stats: () => api<Record<string, number>>("/admin/stats"),
  verifications: () => api<VerificationQueueItem[]>("/admin/verifications"),
  decide: (id: string, decision: "verified" | "rejected", reason?: string) =>
    api<{ ok: boolean; status: string }>(`/admin/verifications/${id}/decision`, {
      method: "POST",
      body: { decision, reason },
    }),
};

export const voiceApi = {
  start: (document_id: string) =>
    api<StartCallResponse>("/voice/calls", { method: "POST", body: { document_id } }),
  end: (voiceCallId: string) => api<{ ok: boolean }>(`/voice/calls/${voiceCallId}/end`, { method: "POST" }),
  saveTranscript: (voiceCallId: string, messages: { speaker: string; text: string }[]) =>
    api<{ stored: number }>(`/voice/calls/${voiceCallId}/transcript`, { method: "POST", body: messages }),
};

export const pushApi = {
  vapidKey: () => api<{ public_key: string; enabled: boolean }>("/push/vapid-key", { auth: false }),
  subscribe: (subscription: PushSubscriptionJSON) =>
    api<{ id: string }>("/push/subscriptions", {
      method: "POST",
      body: { endpoint: subscription.endpoint, keys: subscription.keys },
    }),
  test: () => api<{ subscriptions: number; due_reminders: number; configured: boolean; message: string }>("/push/test", { method: "POST" }),
};

export type { User };
