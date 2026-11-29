<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type Overview } from '#lib/api';

	let overview = $state<Overview | null>(null);
	let consumption = $state<{ hour: string; pulses: number }[]>([]);
	let climate = $state<NonNullable<Overview['latest_climate']>[]>([]);
	let doors = $state<{ ts: string; is_open: number }[]>([]);
	let error = $state('');

	async function refresh() {
		try {
			[overview, consumption, climate, doors] = await Promise.all([
				api.overview(),
				api.consumption(),
				api.climate(),
				api.doors()
			]);
			error = '';
		} catch (exc) {
			error = exc instanceof Error ? exc.message : String(exc);
		}
	}

	onMount(() => {
		refresh();
		const id = setInterval(refresh, 15000);
		return () => clearInterval(id);
	});
</script>

{#if error}<p class="error">{error}</p>{/if}

{#if overview}
	<section class="grid cols-3">
		<article class="card">
			<div class="muted">Видано всього</div>
			<div class="metric">{overview.total_litres.toFixed(2)} л</div>
			<div class="muted">{overview.total_pulses} імп.</div>
		</article>
		<article class="card">
			<div class="muted">Доза</div>
			<div class="metric">{overview.settings.dose_litres.toFixed(2)} л</div>
			<div class="muted">{overview.settings.pulses_per_litre} імп/л</div>
		</article>
		<article class="card">
			<div class="muted">Клімат</div>
			{#if overview.latest_climate}
				<div class="metric">
					{overview.latest_climate.temperature_c.toFixed(1)}°C
				</div>
				<div class="muted">Rh {overview.latest_climate.humidity_rh.toFixed(0)}%</div>
			{:else}
				<div class="metric">—</div>
				<div class="muted">немає даних</div>
			{/if}
		</article>
	</section>
{/if}

<section class="grid cols-2" style="margin-top: 1rem">
	<article class="card">
		<h2>Споживання по годинах</h2>
		{#if consumption.length === 0}
			<p class="muted">Поки порожньо</p>
		{:else}
			<table>
				<thead>
					<tr><th>Година</th><th>Імпульси</th></tr>
				</thead>
				<tbody>
					{#each consumption.slice().reverse() as row}
						<tr>
							<td>{row.hour}</td>
							<td>{row.pulses}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		{/if}
	</article>
	<article class="card">
		<h2>Двері</h2>
		{#if doors.length === 0}
			<p class="muted">Подій немає</p>
		{:else}
			<table>
				<thead>
					<tr><th>Час</th><th>Стан</th></tr>
				</thead>
				<tbody>
					{#each doors as row}
						<tr>
							<td>{row.ts}</td>
							<td>{row.is_open ? 'відчинено' : 'зачинено'}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		{/if}
	</article>
</section>

<style>
	.metric {
		font-family: var(--font-display);
		font-size: 2rem;
		margin: 0.35rem 0;
	}

	h2 {
		margin: 0 0 0.75rem;
		font-size: 1.2rem;
	}
</style>
