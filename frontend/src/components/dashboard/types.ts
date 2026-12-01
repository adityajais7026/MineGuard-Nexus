export type DataScope = 'all' | 'operational' | 'demo';

export interface ComplianceCounts {
  compliant: number;
  pending_evidence: number;
  under_review: number;
  non_compliant: number;
  expired: number;
}

export interface MineOverviewRow {
  id: string;
  code: string;
  name: string;
  mine_type: string;
  state: string;
  district: string;
  is_demo: boolean;
  departments: number;
  locations: number;
  workers: number;
  open_incidents: number;
  critical_incidents: number;
  compliance_pct: number;
  env_alerts: number;
  overdue_actions: number;
}

export interface SuperAdminSummary {
  role: 'super_admin';
  total_mines: number;
  active_mines: number;
  total_departments: number;
  total_locations: number;
  total_users: number;
  active_users: number;
  inactive_users: number;
  users_by_role: Record<string, number>;
  total_incidents: number;
  open_incidents: number;
  critical_incidents: number;
  resolved_incidents: number;
  active_ai_alerts: number;
  simulated_ai_alerts: number;
  uploaded_ai_alerts: number;
  environmental_violations: number;
  offline_sensors: number;
  compliance_summary: ComplianceCounts;
  pending_inspections: number;
  overdue_corrective_actions: number;
  mines_overview: MineOverviewRow[];
}

export interface MineManagerSummary {
  role: 'mine_manager';
  mine: {
    id: string;
    code: string;
    name: string;
    mine_type: string;
    state: string;
    district: string;
    license_number?: string | null;
    is_demo: boolean;
  } | null;
  total_departments: number;
  total_locations: number;
  ca_total: number;
  ca_completed: number;
  ca_completion_rate_pct: number;
  pending_verifications_count: number;
  pending_verifications: Array<{
    id: string;
    action_code: string;
    title: string;
    priority: string;
    assignee_name?: string | null;
    due_date: string;
  }>;
  overdue_actions: Array<{
    id: string;
    action_code: string;
    title: string;
    priority: string;
    status: string;
    assignee_name?: string | null;
    due_date: string;
  }>;
  compliance_breakdown: ComplianceCounts;
  inspection_summary: {
    total: number;
    scheduled: number;
    in_progress: number;
    completed: number;
    violations_found: number;
  };
  high_priority_risks: Array<{
    id: string;
    incident_number: string;
    title: string;
    category: string;
    severity: string;
    status: string;
    location_name?: string | null;
    reported_at: string;
  }>;
}

export interface SafetyOfficerSummary {
  role: 'safety_officer';
  ai_alerts_total: number;
  ai_alerts_pending: number;
  ai_alerts_confirmed: number;
  ai_alerts_simulated: number;
  ai_alerts_uploaded: number;
  ppe_violation_incidents: number;
  pending_triage_count: number;
  open_investigations_count: number;
  safety_inspections_upcoming: number;
  pending_ca_verifications_count: number;
  recent_ai_alerts: Array<{
    id: string;
    event_code: string;
    source_type: string;
    camera_label?: string | null;
    location_name?: string | null;
    violation_flag: boolean;
    violation_summary?: string | null;
    detected_classes: string[];
    max_confidence: number;
    review_status: string;
    is_demo: boolean;
    detected_at: string;
  }>;
  pending_triage_incidents: Array<{
    id: string;
    incident_number: string;
    title: string;
    category: string;
    severity: string;
    status: string;
    reporter_name?: string | null;
    location_name?: string | null;
    reported_at: string;
  }>;
  pending_ca_verifications: Array<{
    id: string;
    action_code: string;
    title: string;
    priority: string;
    assignee_name?: string | null;
    due_date: string;
  }>;
}

export interface EnvSensorBrief {
  id: string;
  sensor_code: string;
  name: string;
  mine_id: string;
  mine_name?: string | null;
  location_name?: string | null;
  parameter_type: string;
  unit: string;
  status: string;
  data_source: string;
  latest_reading_id?: string | null;
  latest_value: number | null;
  latest_alert_level: string;
  latest_acknowledged: boolean;
  is_simulated: boolean;
  recorded_at?: string | null;
}

export interface EnvironmentalOfficerSummary {
  role: 'environmental_officer';
  total_sensors: number;
  online_sensors: number;
  offline_sensors: number;
  maintenance_sensors: number;
  normal_sensors: number;
  warning_sensors: number;
  critical_sensors: number;
  environmental_incidents_open: number;
  environmental_cas_pending: number;
  active_violations: EnvSensorBrief[];
  offline_sensor_list: EnvSensorBrief[];
  parameter_summary: Array<{
    parameter_type: string;
    unit: string;
    latest_avg: number;
    sensor_count: number;
  }>;
  environmental_incidents: Array<{
    id: string;
    incident_number: string;
    title: string;
    severity: string;
    status: string;
    location_name?: string | null;
    reported_at: string;
  }>;
}

export interface ComplianceOfficerSummary {
  role: 'compliance_officer';
  total_requirements: number;
  total_records: number;
  status_counts: ComplianceCounts;
  overdue_deadlines_count: number;
  upcoming_deadlines_count: number;
  inspections_total: number;
  inspections_scheduled: number;
  inspections_with_violations: number;
  total_violation_findings: number;
  compliance_cas_open: number;
  compliance_cas_awaiting_verification: number;
  actionable_records: Array<{
    id: string;
    requirement_code: string;
    requirement_title: string;
    regulatory_category: string;
    department_name?: string | null;
    status: string;
    expiry_date?: string | null;
    next_review_date?: string | null;
  }>;
}

export interface SiteSupervisorSummary {
  role: 'site_supervisor';
  assigned_location: {
    id: string;
    code: string;
    name: string;
    zone_type: string;
    risk_classification: string;
  } | null;
  mine_locations_count: number;
  active_workforce_count: number;
  worker_hazards_awaiting_review_count: number;
  assigned_incidents_count: number;
  equipment_hazards_open: number;
  assigned_inspections_pending: number;
  worker_hazards_awaiting_review: Array<{
    id: string;
    incident_number: string;
    title: string;
    category: string;
    severity: string;
    status: string;
    reporter_name?: string | null;
    location_name?: string | null;
    reported_at: string;
  }>;
  assigned_inspections: Array<{
    id: string;
    inspection_code: string;
    title: string;
    category: string;
    status: string;
    location_name?: string | null;
    scheduled_at: string;
  }>;
  assigned_actions: Array<{
    id: string;
    action_code: string;
    title: string;
    priority: string;
    status: string;
    due_date: string;
    is_overdue: boolean;
  }>;
}

export interface WorkerSummary {
  role: 'worker';
  profile: {
    employee_id: string;
    full_name: string;
    designation: string;
    shift: string;
    mine_name?: string | null;
    department_name?: string | null;
    location_name?: string | null;
    supervisor_name?: string | null;
    safety_training_valid_until?: string | null;
    medical_fitness_status: string;
    status: string;
  };
  my_incidents_total: number;
  my_incidents_open: number;
  my_incidents_resolved: number;
  my_recent_reports: Array<{
    id: string;
    incident_number: string;
    title: string;
    category: string;
    severity: string;
    status: string;
    location_name?: string | null;
    reported_at: string;
  }>;
  my_assigned_tasks: Array<{
    id: string;
    action_code: string;
    title: string;
    priority: string;
    status: string;
    due_date: string;
    is_overdue: boolean;
  }>;
  safety_instructions: string[];
}

export type RoleSummary =
  | SuperAdminSummary
  | MineManagerSummary
  | SafetyOfficerSummary
  | EnvironmentalOfficerSummary
  | ComplianceOfficerSummary
  | SiteSupervisorSummary
  | WorkerSummary;

export interface DashboardOverviewResponse {
  primary_role: string;
  kpis: {
    total_workers: number;
    active_incidents: number;
    critical_alerts: number;
    pending_corrective_actions: number;
    overdue_corrective_actions: number;
    resolved_incidents: number;
    compliance_percentage: number;
    upcoming_inspections: number;
    environmental_status: string;
    environmental_alerts: number;
    environmental_is_simulated: boolean;
    ai_pending_reviews: number;
  };
  role_summary: RoleSummary;
  data_breakdown?: {
    operational_incidents: number;
    demo_incidents: number;
    operational_actions: number;
    demo_actions: number;
    operational_compliance: number;
    demo_compliance: number;
    operational_inspections: number;
    demo_inspections: number;
    has_demo_data: boolean;
  };
  safety_trends: Array<{ date: string; reported: number; resolved: number }>;
  department_performance: Array<{
    department: string;
    code: string;
    open_incidents: number;
    resolved_incidents: number;
    pending_actions: number;
    compliance_pct: number;
  }>;
  recent_incidents: Array<{
    id: string;
    incident_number: string;
    title: string;
    category: string;
    severity: string;
    status: string;
    mine_name?: string | null;
    location_name?: string | null;
    is_demo?: boolean;
    reported_at: string;
  }>;
  environmental_snapshot: Array<{
    sensor_id?: string;
    reading_id?: string;
    sensor_code: string;
    sensor_name?: string;
    location_name?: string | null;
    parameter_type: string;
    value: number;
    unit: string;
    alert_level: string;
    is_simulated: boolean;
    acknowledged?: boolean;
    recorded_at: string;
  }>;
  priority_alerts: Array<{
    id: string;
    title: string;
    message: string;
    event_type?: string;
    priority: string;
    is_read: boolean;
    created_at: string;
  }>;
  recent_activities: Array<{
    id: string;
    action: string;
    actor_name?: string;
    entity_type: string;
    entity_id: string | null;
    created_at: string;
  }>;
}
