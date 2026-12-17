export type Household = {
  id: number; name: string; address: string;
  zone?: string; barangay?: string; municipality?: string; province?: string;
};
export type Paginated<T> = { count: number; next: string | null; previous: string | null; results: T[] };
export type AdminUser = {
  id: number;
  first_name: string;
  last_name: string;
  is_active: boolean;
  date_joined: string;
  households: Household[];
};
export type DashboardData = {
  household: { id: number; name: string };
  current_flow_rate: number | null;
  current_pressure: number | null;
  current_water_volume_liters: number | null;
  last_reading_at: string | null;
  today_consumption_liters: number;
  max_daily_consumption_liters: number;
  average_hourly_usage_liters: number;
  devices: {
    id: number;
    name: string;
    status: string;
    last_seen: string | null;
    sensors: { id: number; sensor_type: string; connection_status: string }[];
  }[];
  active_leak: { id: number; stage: number; status: string; duration_hours: number } | null;
  unread_alerts: number;
  month_to_date_consumption_cubic_meters: number;
  minimum_charge_volume_cubic_meters: number;
  current_bill: number;
  projected_bill: number;
  projected_consumption_cubic_meters: number;
};
export type UsageSummary = { id: number; period_type: string; period_start: string; total_consumption: number; total_cubic_meters: number };
export type MonthlyMetrics = {
  month: string;
  total_consumption_liters: number;
  average_flow_rate_lpm: number;
  average_pressure_psi: number | null;
  estimated_bill_php: number;
  reading_count: number;
};
export type Reading = {
  id: number; household: number; sensor: number; timestamp: string; flow_rate: number; water_volume: number;
  pressure_level: number | null; sampling_interval: number; is_anomalous: boolean;
};
export type AdminDevice = {
  id: number;
  household: number;
  device_name: string;
  status: string;
  last_seen: string | null;
  firmware_version: string;
  sensors: { id: number; sensor_type: string; connection_status: string }[];
  latest_telemetry: {
    timestamp: string;
    flow_rate: number;
    flow_pulse_count: number | null;
    pressure_level: number | null;
    pressure_pin_voltage_v: number | null;
    pressure_sensor_voltage_v: number | null;
    sampling_interval: number;
    wifi_rssi_dbm: number | null;
    uptime_seconds: number | null;
  } | null;
};
export type SystemLog = {
  id: number;
  level: string;
  source: string;
  message: string;
  device: number | null;
  household: number | null;
  created_at: string;
};
export type Leak = {
  id: number; household?: number; household_name?: string; household_owner?: string;
  detected_at: string; resolved_at: string | null; status: string; stage: number;
  classification: string; duration_hours: number; avg_flow_rate: number; avg_pressure: number | null;
  recommended_steps: { urgency: string; message: string; checklist: { priority: number; item: string; how: string }[] } | null;
};
export type Alert = {
  id: number; household?: number; household_name?: string; household_owner?: string;
  alert_type: string; severity: string; message: string; sent_at: string; is_read: boolean;
};
export type Forecast = {
  forecast_month: string; consumed_to_date: number; current_bill: number; predicted_consumption: number; predicted_bill: number;
  average_flow_rate: number; method: string; cost_per_cubic_meter: number | null; schedule: string;
  pressure_signal?: { possible_leak: boolean; drop_percent: number } | null;
  current_bill_breakdown: { label: string; cubic_meters: number; rate: number | null; amount: number }[];
  breakdown: { label: string; cubic_meters: number; rate: number | null; amount: number }[];
};
export type BillCalculation = {
  cubic_meters: number;
  minimum_volume: number;
  total: number;
  cost_per_cubic_meter: number | null;
  schedule: string;
  breakdown: { label: string; cubic_meters: number; rate: number | null; amount: number }[];
};
export type RateTier = {
  lower_bound: string | number;
  upper_bound: string | number | null;
  rate_per_cubic_meter: string | number;
};
export type RateSchedule = {
  id: number;
  name: string;
  meter_size: string;
  minimum_volume: string | number;
  minimum_charge: string | number;
  effective_from: string | null;
  tiers: RateTier[];
};