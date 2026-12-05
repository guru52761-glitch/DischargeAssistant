export type Role = "patient" | "doctor" | "hospital_admin" | "platform_admin";

export interface User {
  id: string;
  email: string;
  full_name: string;
  first_name?: string;
  role: Role;
  email_verified: boolean;
  mfa_enabled?: boolean;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: User;
}

export interface Profile {
  id: string;
  email: string;
  full_name: string;
  role: Role;
  preferred_language?: string | null;
  consents: string[];
  voice_enabled: boolean;
  mfa_enabled: boolean;
}

export type DocStatus =
  | "uploaded"
  | "extracting_text"
  | "extracting"
  | "organizing"
  | "simplifying"
  | "verifying"
  | "needs_review"
  | "verified"
  | "published"
  | "failed"
  | "rejected"
  | "archived";

export interface DocumentSummary {
  id: string;
  filename: string;
  mime_type: string;
  status: DocStatus;
  status_reason?: string | null;
  page_count?: number | null;
  created_at?: string | null;
  published_at?: string | null;
  hospital?: string | null;
  open_flags: number;
}

export interface DocumentStatusOut {
  id: string;
  status: DocStatus;
  status_reason?: string | null;
  page_count?: number | null;
  open_flags: number;
  item_count: number;
  verified_count: number;
}

export interface SourceSpan {
  page_number: number | null;
  char_start: number;
  char_end: number;
  quoted_text: string;
}

export interface ScheduleSlot {
  time: string;
  slot: string;
  rule: string;
}

export interface Medication {
  name: string;
  strength?: string | null;
  dose?: string | null;
  route?: string | null;
  frequency_text?: string | null;
  frequency_code?: string | null;
  timing_notes?: string | null;
  with_food?: boolean | null;
  duration_text?: string | null;
  duration_days?: number | null;
  schedule: ScheduleSlot[];
}

export interface FollowUp {
  with_whom?: string | null;
  scheduled_date?: string | null;
  relative_text?: string | null;
  purpose?: string | null;
  location?: string | null;
}

export interface PlanItem {
  id: string;
  type: string;
  text: string;
  raw_text?: string;
  simplified_text?: string | null;
  status: string;
  confidence: number;
  urgency?: string | null;
  source: SourceSpan | null;
  medication: Medication | null;
  follow_up: FollowUp | null;
  flags: { id: string; flag_type: string; detail: string }[];
}

export interface TodaySlot {
  time: string;
  slot: string;
  item_id: string;
  name: string;
  dose?: string | null;
  text: string;
  rule: string;
}

export interface UnclearItem {
  id: string;
  type: string;
  label: string;
  flags: { flag_type: string; detail: string }[];
}

export interface Plan {
  document: {
    id: string;
    filename: string;
    status: DocStatus;
    page_count?: number | null;
    discharge_date?: string | null;
    published_at?: string | null;
    created_at?: string | null;
    hospital?: string | null;
  };
  warning_signs: PlanItem[];
  today_schedule: TodaySlot[];
  medications: PlanItem[];
  follow_ups: PlanItem[];
  precautions: PlanItem[];
  diet: PlanItem[];
  activity: PlanItem[];
  summary: PlanItem[];
  unclear: UnclearItem[];
  open_flags: { id: string; item_id: string | null; flag_type: string; detail: string }[];
  disclaimer: string;
}

export interface Citation {
  item_id: string;
  label: string;
}

export interface ChatAnswer {
  answer: string;
  cited_item_ids: string[];
  citations: Citation[];
  refusal_reason?: string | null;
  escalation: boolean;
  disclaimer: string;
}

export interface ChatMessage {
  id?: string;
  role: "user" | "assistant";
  content: string;
  cited_item_ids?: string[] | null;
  refusal_reason?: string | null;
  citations?: Citation[];
  created_at?: string | null;
}

export interface Reminder {
  id: string;
  reminder_type: string;
  title: string;
  body: string;
  fire_at: string;
  status: string;
  source_item_id?: string | null;
}

export interface Impact {
  total_items: number;
  verified_items: number;
  traceable_items: number;
  open_flags: number;
  jargon_terms: string[];
  jargon_count: number;
  medication: { medications: number; fields_filled_percent: number };
  simplification_coverage: number;
}

export interface Overview {
  patient: { first_name: string };
  documents: { id: string; filename: string; status: DocStatus; created_at?: string | null }[];
  upcoming_reminders: { id: string; type: string; title: string; fire_at: string }[];
  voice_enabled: boolean;
  disclaimer: string;
}

export interface ReviewFlag {
  id: string;
  document_id: string;
  item_id: string | null;
  flag_type: string;
  detail: string;
  status: string;
  item_text?: string | null;
  item_type?: string | null;
  source: SourceSpan | null;
  page_preview?: string | null;
}

export interface ReviewDoc {
  id: string;
  filename: string;
  mime_type: string;
  status: DocStatus;
  status_reason?: string | null;
  page_count?: number | null;
  created_at?: string | null;
  hospital?: string | null;
  open_flags: number;
  patient_name?: string;
}

export interface ReviewQueue {
  flags: ReviewFlag[];
  document_id: string;
  document: ReviewDoc;
}

export interface PageImage {
  page_number: number;
  extraction_method: string;
  mean_confidence: number | null;
  text: string;
  words: { text: string; char_start: number; char_end: number; bbox: number[]; confidence: number }[];
  image_data_url: string | null;
}

export interface VerificationQueueItem {
  id: string;
  subject_type: "hospital" | "doctor";
  subject_id: string;
  subject_name: string;
  status: string;
  submitted_at: string | null;
  details: Record<string, unknown>;
}

export interface DemoAccount {
  role: Role;
  email: string;
  name: string;
  password: string;
}

export interface MetaConfig {
  app_name: string;
  env: string;
  voice_enabled: boolean;
  ocr_engine: string;
  llm_provider: string;
  demo_mode: boolean;
  disclaimer: string;
  max_upload_mb: number;
  consent_texts: Record<string, string>;
}

export interface StartCallResponse {
  voice_call_id: string;
  token: string;
  room_name?: string | null;
  agent_name?: string | null;
  stt?: Record<string, unknown> | null;
  llm?: Record<string, unknown> | null;
  tts?: Record<string, unknown> | null;
}

export interface VoiceProviderSummary {
  stt?: Record<string, unknown> | null;
  llm?: Record<string, unknown> | null;
  tts?: Record<string, unknown> | null;
}
