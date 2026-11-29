export type Role = 'admin' | 'service' | 'user';

export type Me = {
	id: number;
	username: string;
	role: Role;
	can_edit_settings: boolean;
	can_manage_users: boolean;
};

export type Settings = {
	pulses_per_litre: number;
	dose_litres: number;
	heat_on_c: number;
	heat_off_c: number;
	updated_at?: string;
	applied_at?: string;
	applied?: boolean;
};

export type TankLevel = 'full' | 'mid' | 'empty';

export type AutomatonStatus = {
	online: boolean;
	heartbeat_at: string | null;
	age_s: number | null;
	board_ok: boolean;
	paused: boolean;
	heater_on: boolean;
	low_water: boolean;
	high_water: boolean;
	tank: TankLevel;
	door_open: boolean;
	dose_pulses: number;
	dose_left_litres: number;
	settings_applied: boolean;
};

export type Overview = {
	settings: Settings;
	total_pulses: number;
	total_litres: number;
	latest_climate: { ts: string; temperature_c: number; humidity_rh: number } | null;
	automaton: AutomatonStatus;
};

export type UserRow = { id: number; username: string; role: Role };

export type BannedIp = {
	ip: string;
	fail_count: number;
	last_fail_at: string | null;
	banned_until: string;
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
	const response = await fetch(path, {
		credentials: 'same-origin',
		headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
		...init
	});
	if (!response.ok) {
		let detail = response.statusText;
		try {
			const body = await response.json();
			detail = body.detail ?? detail;
		} catch {
			/* ignore */
		}
		throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
	}
	if (response.status === 204) {
		return undefined as T;
	}
	return (await response.json()) as T;
}

export const api = {
	login: (username: string, password: string) =>
		request<Me>('/api/login', {
			method: 'POST',
			body: JSON.stringify({ username, password })
		}),
	logout: () => request<{ ok: boolean }>('/api/logout', { method: 'POST' }),
	me: () => request<Me | null>('/api/me'),
	overview: () => request<Overview>('/api/overview'),
	automaton: () => request<AutomatonStatus>('/api/automaton'),
	settings: () => request<Settings>('/api/settings'),
	saveSettings: (body: Partial<Settings>) =>
		request<Settings>('/api/settings', { method: 'PUT', body: JSON.stringify(body) }),
	climate: () =>
		request<{ ts: string; temperature_c: number; humidity_rh: number }[]>(
			'/api/climate?limit=48'
		),
	consumption: () =>
		request<{ hour: string; pulses: number }[]>('/api/consumption?limit=48'),
	doors: () => request<{ ts: string; is_open: number }[]>('/api/doors?limit=30'),
	users: () => request<UserRow[]>('/api/users'),
	createUser: (body: { username: string; password: string; role: Role }) =>
		request<UserRow>('/api/users', { method: 'POST', body: JSON.stringify(body) }),
	updateUser: (id: number, body: { password?: string; role?: Role }) =>
		request<UserRow>(`/api/users/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
	deleteUser: (id: number) => request<{ ok: boolean }>(`/api/users/${id}`, { method: 'DELETE' }),
	bans: () => request<BannedIp[]>('/api/bans'),
	unban: (ip: string) =>
		request<{ ok: boolean }>(`/api/bans/${encodeURIComponent(ip)}`, { method: 'DELETE' })
};
