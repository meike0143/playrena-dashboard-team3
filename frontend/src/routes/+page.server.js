import { env } from '$env/dynamic/private';
import { error, fail, redirect } from '@sveltejs/kit';
import {
	clearFailedLogins,
	clearSessionCookieOptions,
	loginIsRateLimited,
	recordFailedLogin,
	SESSION_COOKIE,
	sessionCookieOptions
} from '#lib/server/auth';

const API_URL = (env.API_INTERNAL_URL || 'http://api:8000').replace(/\/$/, '');
const INVALID_CREDENTIALS = 'Username or password is incorrect.';

function currentMonth() {
	const parts = new Intl.DateTimeFormat('en-CA', {
		timeZone: 'Europe/Amsterdam',
		year: 'numeric',
		month: '2-digit'
	}).formatToParts(new Date());
	const year = parts.find((part) => part.type === 'year')?.value;
	const month = parts.find((part) => part.type === 'month')?.value;
	return `${year}-${month}`;
}

function monthBounds(month) {
	if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(month)) {
		error(400, 'month must be in YYYY-MM format.');
	}
	const [year, monthNumber] = month.split('-').map(Number);
	const lastDay = new Date(Date.UTC(year, monthNumber, 0)).getUTCDate();
	return {
		start: `${month}-01`,
		end: `${month}-${String(lastDay).padStart(2, '0')}`
	};
}

async function responseError(response, fallback) {
	const payload = await response.json();
	error(response.status, payload.detail || fallback);
}

export async function load({ fetch, url, cookies, setHeaders }) {
	setHeaders({ 'cache-control': 'no-store' });
	const token = cookies.get(SESSION_COOKIE);
	if (!token) return { authenticated: false };

	let verifyResponse;
	try {
		verifyResponse = await fetch(`${API_URL}/auth/verify`, {
			headers: { Authorization: `Bearer ${token}` }
		});
	} catch {
		error(503, 'Authentication service is unavailable.');
	}

	if (verifyResponse.status === 401) {
		cookies.set(SESSION_COOKIE, '', clearSessionCookieOptions());
		return { authenticated: false };
	}
	if (!verifyResponse.ok) {
		await responseError(verifyResponse, 'Could not verify the dashboard session.');
	}
	const { username } = await verifyResponse.json();

	const defaultMonth = currentMonth();
	const month = url.searchParams.get('month') || defaultMonth;
	const bounds = monthBounds(month);
	const search = new URLSearchParams();
	search.set('start_date', bounds.start);
	search.set('end_date', bounds.end);

	let dashboardResponse;
	try {
		dashboardResponse = await fetch(`${API_URL}/dashboard?${search.toString()}`, {
			headers: { Authorization: `Bearer ${token}` }
		});
	} catch {
		error(503, 'Dashboard API is unavailable. Start the Docker Compose services and run the ingestion profile.');
	}

	if (!dashboardResponse.ok) {
		await responseError(dashboardResponse, 'Dashboard data is not available.');
	}

	const dashboard = await dashboardResponse.json();
	const dataFirstMonth = dashboard.data_period.start.slice(0, 7);
	const dataLastMonth = dashboard.data_period.end.slice(0, 7);
	const firstMonth = dataFirstMonth < defaultMonth ? dataFirstMonth : defaultMonth;
	const lastMonth = dataLastMonth > defaultMonth ? dataLastMonth : defaultMonth;
	if (month < firstMonth || month > lastMonth) {
		error(400, `No booking data is available for ${month}.`);
	}

	return {
		authenticated: true,
		username,
		dashboard,
		selectedMonth: month,
		firstMonth,
		lastMonth
	};
}

export const actions = {
	login: async ({ request, cookies, getClientAddress, fetch }) => {
		const clientAddress = getClientAddress();
		if (loginIsRateLimited(clientAddress)) {
			return fail(429, { error: 'Too many failed sign-in attempts. Try again in 15 minutes.' });
		}

		const formData = await request.formData();
		const username = String(formData.get('username') || '');
		const password = String(formData.get('password') || '');
		if (!username.trim() || !password || username.length > 80 || password.length > 1024) {
			recordFailedLogin(clientAddress);
			return fail(401, { error: INVALID_CREDENTIALS });
		}

		let response;
		try {
			response = await fetch(`${API_URL}/auth/login`, {
				method: 'POST',
				headers: { 'content-type': 'application/json' },
				body: JSON.stringify({ username, password })
			});
		} catch {
			return fail(503, { error: 'Authentication service is unavailable.' });
		}

		if (response.status === 401) {
			recordFailedLogin(clientAddress);
			return fail(401, { error: INVALID_CREDENTIALS });
		}
		if (!response.ok) {
			return fail(503, { error: 'Could not sign in. Try again later.' });
		}

		const result = await response.json();
		if (typeof result.access_token !== 'string' || result.token_type !== 'bearer') {
			error(502, 'Authentication service returned an invalid session.');
		}
		clearFailedLogins(clientAddress);
		cookies.set(SESSION_COOKIE, result.access_token, sessionCookieOptions());
		redirect(303, '/');
	},
	logout: async ({ cookies, fetch }) => {
		const token = cookies.get(SESSION_COOKIE);
		if (token) {
			try {
				const response = await fetch(`${API_URL}/auth/logout`, {
					method: 'POST',
					headers: { Authorization: `Bearer ${token}` }
				});
				if (!response.ok) {
					return fail(503, { error: 'Could not revoke the session. Try signing out again.' });
				}
			} catch {
				return fail(503, { error: 'Authentication service is unavailable. Try signing out again.' });
			}
		}
		cookies.set(SESSION_COOKIE, '', clearSessionCookieOptions());
		redirect(303, '/');
	}
};
