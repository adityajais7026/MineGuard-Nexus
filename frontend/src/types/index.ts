export type RoleCode =
  | 'super_admin'
  | 'mine_manager'
  | 'safety_officer'
  | 'environmental_officer'
  | 'compliance_officer'
  | 'site_supervisor'
  | 'worker';

export const ROLE_LABELS: Record<string, string> = {
  super_admin: 'Super Administrator',
  mine_manager: 'Mine Manager',
  safety_officer: 'Safety Officer',
  environmental_officer: 'Environmental Officer',
  compliance_officer: 'Compliance Officer',
  site_supervisor: 'Site Supervisor',
  worker: 'Worker',
};

export interface UserMe {
  id: string;
  email: string;
  full_name: string;
  phone?: string | null;
  employee_code?: string | null;
  status: string;
  is_verified: boolean;
  last_login_at?: string | null;
  mine_id?: string | null;
  department_id?: string | null;
  assigned_location_id?: string | null;
  roles: string[];
  permissions: string[];
  mine_name?: string | null;
  department_name?: string | null;
  location_name?: string | null;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: UserMe;
}

export interface Mine {
  id: string;
  code: string;
  name: string;
  mine_type: string;
  state: string;
  district: string;
  license_number?: string | null;
  status: string;
  is_demo: boolean;
}

export interface Department {
  id: string;
  mine_id: string;
  code: string;
  name: string;
  description?: string | null;
  is_active: boolean;
}

export interface MineLocation {
  id: string;
  mine_id: string;
  department_id?: string | null;
  code: string;
  name: string;
  zone_type: string;
  depth_level_m?: number | null;
  risk_classification: string;
  is_active: boolean;
}

export interface AdminUser {
  id: string;
  email: string;
  full_name: string;
  phone?: string | null;
  employee_code?: string | null;
  status: string;
  mine_id?: string | null;
  mine_name?: string | null;
  department_id?: string | null;
  department_name?: string | null;
  assigned_location_id?: string | null;
  location_name?: string | null;
  roles: string[];
  last_login_at?: string | null;
  created_at: string;
}

export interface RoleDetail {
  id: string;
  code: string;
  name: string;
  description?: string | null;
  permissions: string[];
}

export interface PermissionItem {
  id: string;
  code: string;
  name: string;
  module: string;
}

export interface SystemSettingItem {
  key: string;
  value_json: Record<string, unknown>;
  description?: string | null;
  updated_at: string;
}

export interface WorkerProfile {
  id: string;
  user_id?: string | null;
  employee_id: string;
  full_name: string;
  designation: string;
  shift: string;
  mine_id: string;
  department_id?: string | null;
  location_id?: string | null;
  contact_number?: string | null;
  emergency_contact?: string | null;
  safety_training_valid_until?: string | null;
  medical_fitness_status: string;
  status: string;
  is_demo: boolean;
  mine_name?: string | null;
  department_name?: string | null;
  location_name?: string | null;
}

export interface NotificationItem {
  id: string;
  event_type: string;
  priority: string;
  title: string;
  message: string;
  entity_type?: string | null;
  entity_id?: string | null;
  is_read: boolean;
  read_at?: string | null;
  created_at: string;
}

export const INCIDENT_CATEGORIES: Array<{ value: string; label: string }> = [
  { value: 'ppe_violation', label: 'PPE Violation' },
  { value: 'unsafe_working_conditions', label: 'Unsafe Working Conditions' },
  { value: 'equipment_failure', label: 'Equipment Failure' },
  { value: 'fire_hazard', label: 'Fire Hazard' },
  { value: 'gas_exposure', label: 'Gas Exposure / Methane Risk' },
  { value: 'roof_fall_risk', label: 'Roof Fall / Strata Risk' },
  { value: 'electrical_hazard', label: 'Electrical Hazard' },
  { value: 'worker_injury', label: 'Worker Injury / Near-Miss' },
  { value: 'unauthorized_access', label: 'Unauthorized Zone Access' },
  { value: 'equipment_hazard', label: 'Equipment-Related Hazard' },
  { value: 'environmental_violation', label: 'Environmental Violation' },
  { value: 'worker_reported', label: 'Worker-Reported Hazard' },
  { value: 'other', label: 'Other Safety Violation' },
];

export const INCIDENT_CATEGORY_LABELS: Record<string, string> = Object.fromEntries(
  INCIDENT_CATEGORIES.map((c) => [c.value, c.label])
);

export interface IncidentHistoryItem {
  id: string;
  changed_by: string;
  actor_name?: string | null;
  previous_status?: string | null;
  new_status: string;
  action: string;
  notes?: string | null;
  created_at: string;
}

export interface IncidentAttachment {
  id: string;
  original_filename: string;
  content_type: string;
  file_size_bytes: number;
  uploaded_by: string;
  uploader_name?: string | null;
  created_at: string;
}

export interface LinkedCorrectiveAction {
  id: string;
  action_code: string;
  title: string;
  priority: string;
  status: string;
  assigned_to: string;
  assignee_name?: string | null;
  due_date: string;
  is_overdue: boolean;
}

export interface Incident {
  id: string;
  incident_number: string;
  title: string;
  description: string;
  category: string;
  severity: string;
  priority: string;
  status: string;
  mine_id: string;
  mine_name?: string | null;
  department_id?: string | null;
  department_name?: string | null;
  location_id?: string | null;
  location_name?: string | null;
  reported_by: string;
  reporter_name?: string | null;
  assigned_to?: string | null;
  assignee_name?: string | null;
  verified_by?: string | null;
  ai_detection_event_id?: string | null;
  investigation_notes?: string | null;
  resolution_summary?: string | null;
  reported_at: string;
  resolved_at?: string | null;
  closed_at?: string | null;
  is_demo: boolean;
  history: IncidentHistoryItem[];
  attachments: IncidentAttachment[];
  linked_corrective_actions: LinkedCorrectiveAction[];
}

export interface CorrectiveActionEvidence {
  id: string;
  submitted_by: string;
  submitter_name?: string | null;
  notes: string;
  attachment_id?: string | null;
  attachment_filename?: string | null;
  submitted_at: string;
}

export interface CorrectiveAction {
  id: string;
  action_code: string;
  title: string;
  description: string;
  source_type: string;
  incident_id?: string | null;
  incident_number?: string | null;
  compliance_record_id?: string | null;
  mine_id: string;
  mine_name?: string | null;
  department_id?: string | null;
  department_name?: string | null;
  assigned_to: string;
  assignee_name?: string | null;
  created_by: string;
  creator_name?: string | null;
  verified_by?: string | null;
  verifier_name?: string | null;
  priority: string;
  status: string;
  due_date: string;
  completed_at?: string | null;
  verified_at?: string | null;
  escalated_at?: string | null;
  verification_notes?: string | null;
  is_overdue: boolean;
  is_demo: boolean;
  evidence_items: CorrectiveActionEvidence[];
}
