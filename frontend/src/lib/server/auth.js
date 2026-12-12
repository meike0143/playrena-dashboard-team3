import { env } from '$env/dynamic/private';

export const SESSION_COOKIE = 'playrena_session';

const LOGIN_WINDOW_MS = 15 * 60 * 1000;
const MAX_FAILED_LOGINS = 5;
const failedLogins = new Map();

function recentFailures(clientAddress) {
	const now = Date.now();
	return (failedLogins.get(clientAddress) || []).filter(
		(timestamp) => now - timestamp < LOGIN_WINDOW_MS
	);
}

export function loginIsRateLimited(clientAddress) {
	return recentFailures(clientAddress).length >= MAX_FAILED_LOGINS;
}

export function recordFailedLogin(clientAddress) {
	const now = Date.now();
	const attempts = recentFailures(clientAddress);
	attempts.push(now);
	failedLogins.set(clientAddress, attempts);
	if (failedLogins.size > 2000) {
		for (const [address, timestamps] of failedLogins) {
			if (timestamps.every((timestamp) => now - timestamp >= LOGIN_WINDOW_MS)) {
				failedLogins.delete(address);
			}
		}
	}
}

export function clearFailedLogins(clientAddress) {
	failedLogins.delete(clientAddress);
}

export function sessionCookieOptions() {
	return {
		httpOnly: true,
		secure: env.AUTH_COOKIE_SECURE === 'true',
		sameSite: 'lax',
		path: '/',
		maxAge: 8 * 60 * 60
	};
}

export function clearSessionCookieOptions() {
	return {
		httpOnly: true,
		secure: env.AUTH_COOKIE_SECURE === 'true',
		sameSite: 'lax',
		path: '/',
		maxAge: 0
	};
}
