<script>
	let { data, form } = $props();

	const dashboard = $derived(data.dashboard);
	const totalAdSpend = $derived(
		dashboard.advertising.length
			? dashboard.advertising.reduce((total, row) => total + (row.spend_eur ?? 0), 0)
			: null
	);
	const adSpendComplete = $derived(dashboard.advertising.every((row) => row.spend_complete));
	const monthlyTrend = $derived.by(() => {
		const totals = new Map();
		for (const day of dashboard.trend) {
			const month = day.date.slice(0, 7);
			totals.set(month, (totals.get(month) || 0) + day.bookings);
		}
		return Array.from(totals, ([month, bookings]) => ({ month, bookings })).sort((a, b) =>
			a.month.localeCompare(b.month)
		);
	});
	const maximumBookings = $derived(
		Math.max(1, ...monthlyTrend.map((row) => row.bookings || 0))
	);
	const hasRevenue = $derived(dashboard.summary.revenue_eur !== null);
	const revenueLabel = $derived(
		!hasRevenue
			? 'Not available'
			: dashboard.summary.revenue_complete
				? 'Complete in source'
				: 'Partial · some rows have no amount'
	);

	function money(value) {
		if (value === null || value === undefined) return 'Not available';
		return new Intl.NumberFormat('en-GB', {
			style: 'currency',
			currency: 'EUR',
			maximumFractionDigits: 0
		}).format(value);
	}

	function number(value) {
		if (value === null || value === undefined) return 'Not available';
		return new Intl.NumberFormat('en-GB', { maximumFractionDigits: 1 }).format(value);
	}

	function shortDate(value) {
		return new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short' }).format(
			new Date(`${value}T00:00:00`)
		);
	}

	function monthLabel(value) {
		return new Intl.DateTimeFormat('en-GB', { month: 'short', year: 'numeric' }).format(
			new Date(`${value}-01T00:00:00`)
		);
	}
</script>

<svelte:head>
	<title>PlayRena · Management dashboard</title>
	<meta
		name="description"
		content="PlayRena management dashboard from the PostgreSQL ETL pipeline."
	/>
</svelte:head>

{#if data.authenticated}
<main class="shell">
	<header class="topbar">
		<a class="brand" href="/" aria-label="PlayRena dashboard home">
			<span class="brand-mark">P</span>
			<span>playrena<span class="brand-dot">.</span></span>
		</a>
		<div class="topbar-meta">
			<span class="live-dot"></span>
			<span>Signed in as {data.username}</span>
			<form method="POST" action="?/logout">
				<button class="sign-out" type="submit">Sign out</button>
			</form>
		</div>
	</header>

	<div class="content">
		{#if form?.error}
			<p class="login-error" role="alert">{form.error}</p>
		{/if}
		<section class="heading">
			<div>
				<p class="eyebrow">BUSINESS INTELLIGENCE</p>
				<h1>Business overview</h1>
				<p class="subtitle">
					Booking, marketing and local weather data for
					{shortDate(dashboard.period.start)} – {shortDate(dashboard.period.end)}.
				</p>
			</div>
			<form class="date-filter" method="GET" aria-label="Filter dashboard period">
				<label>
					<span>From</span>
					<input type="date" name="start_date" value={data.startDate} max={data.endDate || undefined} />
				</label>
				<label>
					<span>To</span>
					<input type="date" name="end_date" value={data.endDate} min={data.startDate || undefined} />
				</label>
				<button type="submit">Apply</button>
			</form>
		</section>

		<div class="notice" role="note">
			<strong>Costs and profit are not shown.</strong>
			<span>No operating-cost data is in the supplied files, so financial results are not estimated.</span>
		</div>

		<section class="kpi-grid" aria-label="Key performance indicators">
			<article class="kpi-card">
				<span class="kpi-label">Bookings</span>
				<strong class="kpi-value">{number(dashboard.summary.bookings)}</strong>
				<span class="kpi-note">Source booking records in selected period</span>
			</article>
			<article class="kpi-card">
				<span class="kpi-label">Reported revenue</span>
				<strong class="kpi-value">{money(dashboard.summary.revenue_eur)}</strong>
				<span class="kpi-note">{revenueLabel}</span>
			</article>
			<article class="kpi-card">
				<span class="kpi-label">Revenue per booking</span>
				<strong class="kpi-value">{money(dashboard.summary.average_revenue_per_booking_eur)}</strong>
				<span class="kpi-note">Based on reported booking amounts only</span>
			</article>
			<article class="kpi-card">
				<span class="kpi-label">Ad spend</span>
				<strong class="kpi-value">{money(totalAdSpend)}</strong>
				<span class="kpi-note">
					{#if !adSpendComplete}Partial source amounts · {/if}
					Full reports overlapping this period; monthly reports are not prorated
				</span>
			</article>
		</section>

		<section class="panel">
			<div class="panel-heading">
				<div>
					<p class="eyebrow">DEMAND</p>
					<h2>Bookings by month</h2>
				</div>
				<span class="period-label">{dashboard.period.start} — {dashboard.period.end}</span>
			</div>
			{#if monthlyTrend.length}
				<div class="chart" role="img" aria-label="Monthly bookings from the booking source data">
					<div class="chart-y">
						<span>{maximumBookings}</span>
						<span>{Math.round(maximumBookings / 2)}</span>
						<span>0</span>
					</div>
					<div class="bar-chart">
						{#each monthlyTrend as month}
							<div class="bar-column" title={`${monthLabel(month.month)}: ${month.bookings} bookings`}>
								<div class="bar" style={`height:${Math.max(3, (month.bookings / maximumBookings) * 100)}%`}></div>
								<span>{monthLabel(month.month)}</span>
							</div>
						{/each}
					</div>
				</div>
			{:else}
				<p class="empty-state">No bookings are recorded in this period.</p>
			{/if}
		</section>

		<div class="two-column">
			<section class="panel">
				<div class="panel-heading">
					<div>
						<p class="eyebrow">ACTIVITIES</p>
						<h2>Booking mix</h2>
					</div>
				</div>
				{#if dashboard.activity_mix.length}
					<div class="table-wrap">
						<table>
							<thead><tr><th>Activity</th><th>Bookings</th><th>Reported revenue</th></tr></thead>
							<tbody>
								{#each dashboard.activity_mix as item}
									<tr>
										<td>{item.activity}</td>
										<td>{number(item.bookings)}</td>
										<td>{money(item.revenue_eur)}</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				{:else}
					<p class="empty-state">No activity data is available for this period.</p>
				{/if}
			</section>

			<section class="panel">
				<div class="panel-heading">
					<div>
						<p class="eyebrow">LOCAL CONDITIONS</p>
						<h2>Weather and demand</h2>
					</div>
				</div>
				<div class="weather-comparison">
					<div>
						<span>Wet days · ≥ 1 mm</span>
						<strong>{number(dashboard.weather_comparison.wet_days.average_bookings)}</strong>
						<small>average bookings · {dashboard.weather_comparison.wet_days.days} days</small>
					</div>
					<div>
						<span>Drier days · &lt; 1 mm</span>
						<strong>{number(dashboard.weather_comparison.drier_days.average_bookings)}</strong>
						<small>average bookings · {dashboard.weather_comparison.drier_days.days} days</small>
					</div>
				</div>
				<p class="fine-print">{dashboard.weather_comparison.note} Weather is matched by booking date to historical Roosendaal-area observations.</p>
			</section>
		</div>

		<section class="panel">
			<div class="panel-heading">
				<div>
					<p class="eyebrow">MARKETING</p>
					<h2>Advertising performance</h2>
				</div>
			</div>
			<p class="fine-print attribution-note">
				Conversions and conversion values are reported by Google/Meta. They are not matched to booking records and
				must not be interpreted as verified booking revenue or ROAS.
			</p>
			{#if dashboard.advertising.length}
				<div class="table-wrap">
					<table>
						<thead>
							<tr>
								<th>Platform</th><th>Spend</th><th>Impressions</th><th>Clicks</th>
								<th>Leads</th><th>Reported conversions</th>
							</tr>
						</thead>
						<tbody>
							{#each dashboard.advertising as item}
								<tr>
									<td>{item.platform}</td>
									<td>{money(item.spend_eur)}</td>
									<td>{number(item.impressions)}</td>
									<td>{number(item.clicks)}</td>
									<td>{number(item.leads)}</td>
									<td>{number(item.reported_conversions)}</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			{:else}
				<p class="empty-state">No ad report periods overlap the selected dates.</p>
			{/if}
		</section>

		<details class="panel quality-panel">
			<summary>
				<span><span class="eyebrow">PIPELINE</span><strong>Data quality and source notes</strong></span>
				<span class="period-label">Booking data: {dashboard.data_period.start} — {dashboard.data_period.end}</span>
			</summary>
			<div class="table-wrap">
				<table>
					<thead><tr><th>Source</th><th>Check</th><th>Value</th><th>Details</th></tr></thead>
					<tbody>
						{#each dashboard.data_quality as item}
							<tr>
								<td>{item.source}</td>
								<td>{item.metric.replaceAll('_', ' ')}</td>
								<td>{number(item.value)}</td>
								<td>{item.details}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
			<ul class="limitations">
				{#each dashboard.limitations as limitation}
					<li>{limitation}</li>
				{/each}
			</ul>
		</details>

		<footer>
			<span>Data loaded through the Docker ETL pipeline into PostgreSQL.</span>
			<span>2027 revenue goal: €400,000 · no goal progress shown without 2027 actuals.</span>
		</footer>
	</div>
</main>
{:else}
<main class="login-shell">
	<section class="login-card">
		<a class="brand login-brand" href="/" aria-label="PlayRena dashboard home">
			<span class="brand-mark">P</span>
			<span>playrena<span class="brand-dot">.</span></span>
		</a>
		<p class="eyebrow">MANAGEMENT DASHBOARD</p>
		<h1>Sign in</h1>
		<p class="subtitle">Use your PlayRena dashboard account to continue.</p>
		<form method="POST" action="?/login" class="login-form">
			<label>
				<span>Username</span>
				<input name="username" type="text" autocomplete="username" required />
			</label>
			<label>
				<span>Password</span>
				<input name="password" type="password" autocomplete="current-password" required />
			</label>
			{#if form?.error}
				<p class="login-error" role="alert">{form.error}</p>
			{/if}
			<button type="submit">Sign in</button>
		</form>
	</section>
</main>
{/if}

<style>
	:global(*) { box-sizing: border-box; }
	:global(body) {
		margin: 0;
		background: #f5f7f8;
		color: #172a26;
		font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
		font-size: 14px;
	}
	:global(button), :global(input) { font: inherit; }
	.shell { min-height: 100vh; }
	.topbar {
		height: 70px;
		padding: 0 max(28px, calc((100vw - 1200px) / 2));
		display: flex;
		align-items: center;
		justify-content: space-between;
		background: #fff;
		border-bottom: 1px solid #e8edeb;
	}
	.brand { display: flex; align-items: center; gap: 10px; color: inherit; font-size: 18px; font-weight: 750; text-decoration: none; }
	.brand-mark { display: grid; width: 34px; height: 34px; place-items: center; border-radius: 11px; background: #136f57; color: white; }
	.brand-dot { color: #15966b; }
	.topbar-meta { display: flex; align-items: center; gap: 8px; color: #62726e; font-size: 12px; }
	.live-dot { width: 8px; height: 8px; border-radius: 50%; background: #15966b; }
	.topbar-meta form { margin-left: 8px; }
	.sign-out { height: 32px; padding: 0 11px; border: 1px solid #dfe7e4; background: white; color: #344842; font-size: 11px; }
	.content { width: min(1200px, calc(100% - 48px)); margin: 0 auto; padding: 38px 0 24px; }
	.heading { display: flex; align-items: end; justify-content: space-between; gap: 24px; margin-bottom: 22px; }
	.eyebrow { margin: 0 0 8px; color: #168263; font-size: 10px; font-weight: 800; letter-spacing: .13em; }
	h1 { margin: 0; font-size: clamp(26px, 4vw, 36px); letter-spacing: -.04em; }
	.subtitle { margin: 8px 0 0; color: #73817e; }
	.date-filter { display: flex; align-items: end; gap: 8px; }
	.date-filter label { display: grid; gap: 5px; color: #73817e; font-size: 11px; }
	input { padding: 9px; border: 1px solid #dfe7e4; border-radius: 8px; background: #fff; color: #243531; }
	button { height: 37px; padding: 0 14px; border: 0; border-radius: 8px; background: #136f57; color: white; font-weight: 700; cursor: pointer; }
	.notice { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 18px; padding: 13px 15px; border: 1px solid #efdfb9; border-radius: 10px; background: #fff9e9; color: #775a1b; }
	.kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-bottom: 16px; }
	.kpi-card, .panel { border: 1px solid #e8edeb; border-radius: 13px; background: #fff; box-shadow: 0 3px 14px #18382c08; }
	.kpi-card { display: flex; min-height: 133px; flex-direction: column; padding: 17px; }
	.kpi-label { color: #667772; font-size: 12px; font-weight: 650; }
	.kpi-value { margin-top: 15px; font-size: clamp(21px, 2.5vw, 29px); letter-spacing: -.04em; }
	.kpi-note { margin-top: 6px; color: #899590; font-size: 11px; }
	.panel { margin-bottom: 16px; padding: 20px; }
	.panel-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 18px; }
	h2 { margin: 0; font-size: 18px; letter-spacing: -.02em; }
	.panel-heading .eyebrow { margin-bottom: 5px; }
	.period-label { color: #87938f; font-size: 11px; }
	.chart { display: flex; height: 230px; gap: 12px; }
	.chart-y { display: flex; width: 26px; flex-direction: column; justify-content: space-between; padding: 4px 0 27px; color: #91a09a; font-size: 10px; text-align: right; }
	.bar-chart { display: flex; flex: 1; align-items: end; gap: 3px; overflow-x: auto; padding: 0 0 24px; border-bottom: 1px solid #e8edeb; background: repeating-linear-gradient(to bottom, transparent 0, transparent 75px, #eef2f0 76px); }
	.bar-column { display: flex; min-width: 62px; height: 100%; flex: 1; flex-direction: column; align-items: center; justify-content: end; gap: 6px; }
	.bar { width: min(20px, 70%); min-height: 3px; border-radius: 5px 5px 0 0; background: #1a9a70; }
	.bar-column span { height: 14px; color: #87938f; font-size: 9px; white-space: nowrap; }
	.two-column { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
	.two-column .panel { min-width: 0; }
	.table-wrap { overflow-x: auto; }
	table { width: 100%; border-collapse: collapse; text-align: left; }
	th { padding: 0 12px 10px; color: #83908c; font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: .06em; white-space: nowrap; }
	td { padding: 12px; border-top: 1px solid #eff2f1; color: #445550; font-size: 12px; }
	td:first-child { color: #263832; font-weight: 650; }
	.weather-comparison { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
	.weather-comparison > div { display: flex; flex-direction: column; padding: 13px; border-radius: 9px; background: #f5f8f7; }
	.weather-comparison span { color: #667772; font-size: 11px; }
	.weather-comparison strong { margin: 10px 0 3px; font-size: 25px; }
	.weather-comparison small { color: #8a9692; font-size: 10px; }
	.fine-print { color: #84918d; font-size: 11px; line-height: 1.6; }
	.attribution-note { margin: -8px 0 16px; }
	.empty-state { padding: 28px 8px; color: #8a9692; text-align: center; }
	.quality-panel summary { display: flex; align-items: center; justify-content: space-between; gap: 15px; cursor: pointer; list-style: none; }
	.quality-panel summary::-webkit-details-marker { display: none; }
	.quality-panel summary > span:first-child { display: grid; gap: 2px; }
	.quality-panel summary strong { font-size: 15px; }
	.quality-panel[open] summary { margin-bottom: 18px; }
	.limitations { margin: 15px 0 0; padding-left: 18px; color: #84918d; font-size: 11px; line-height: 1.7; }
	footer { display: flex; justify-content: space-between; gap: 14px; padding: 4px 2px; color: #8a9692; font-size: 10px; }
	.login-shell { display: grid; min-height: 100vh; place-items: center; padding: 24px; }
	.login-card { width: min(420px, 100%); padding: 32px; border: 1px solid #e8edeb; border-radius: 16px; background: white; box-shadow: 0 12px 40px #18382c0d; }
	.login-brand { margin-bottom: 36px; }
	.login-card h1 { font-size: 30px; }
	.login-form { display: grid; gap: 16px; margin-top: 24px; }
	.login-form label { display: grid; gap: 7px; color: #52635e; font-size: 12px; font-weight: 650; }
	.login-form input { width: 100%; }
	.login-form button { width: 100%; height: 42px; margin-top: 4px; }
	.login-error { padding: 11px 12px; border: 1px solid #f1d0cb; border-radius: 8px; background: #fff5f3; color: #9c3d31; font-size: 12px; line-height: 1.5; }
	@media (max-width: 820px) {
		.kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
		.heading { align-items: start; flex-direction: column; }
		.two-column { grid-template-columns: 1fr; gap: 0; }
	}
	@media (max-width: 560px) {
		.topbar { padding: 0 18px; }
		.topbar-meta { font-size: 0; }
		.content { width: calc(100% - 28px); padding-top: 26px; }
		.date-filter { width: 100%; flex-wrap: wrap; }
		.date-filter label { flex: 1; }
		.date-filter input { width: 100%; }
		.kpi-grid { gap: 9px; }
		.kpi-card { min-height: 120px; padding: 13px; }
		.panel { padding: 15px; }
		.quality-panel summary { align-items: start; flex-direction: column; }
		footer { flex-direction: column; }
	}
</style>
