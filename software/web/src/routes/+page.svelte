<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type Overview } from '#lib/api';

	let overview = $state<Overview | null>(null);
	let consumption = $state<{ hour: string; pulses: number }[]>([]);
	let climate = $state<NonNullable<Overview['latest_climate']>[]>([]);
	let doors = $state<{ ts: string; is_open: number }[]>([]);
	let error = $state('');

	function modeLabel(overview: Overview): string {
		const a = overview.automaton;
		if (!a.online) return 'офлайн';
		if (!a.board_ok) return 'немає звʼязку з платою';
		if (a.low_water) return 'немає води';
		if (a.paused) return 'пауза';
		if (a.dose_pulses > 0) return 'видача';
		return 'готовий';
	}

	function tankLabel(overview: Overview): string {
		if (!overview.automaton.online) return '—';
		switch (overview.automaton.tank) {
			case 'full':
				return 'повний';
			case 'empty':
				return 'пустий';
			default:
				return 'середній';
		}
	}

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
		const id = setInterval(refresh, 5000);
		return () => clearInterval(id);
	});
</script>

{#if error}<p class="error">{error}</p>{/if}

{#if overview}
	<section class="grid cols-5">
		<article class="card">
			<div class="muted">Автомат</div>
			<div class="metric" class:ok={overview.automaton.online && overview.automaton.board_ok} class:warn={overview.automaton.online && !overview.automaton.board_ok} class:bad={!overview.automaton.online}>
				{modeLabel(overview)}
			</div>
			<div class="muted flags">
				{#if overview.automaton.online}
					<span>{overview.automaton.heater_on ? 'нагрів увімк.' : 'нагрів вимк.'}</span>
					<span>{overview.automaton.door_open ? 'двері відч.' : 'двері зач.'}</span>
					{#if overview.automaton.dose_pulses > 0}
						<span>залишок {overview.automaton.dose_left_litres.toFixed(2)} л</span>
					{/if}
					{#if !overview.automaton.settings_applied}
						<span class="warn-text">налаштування не підхоплені</span>
					{/if}
				{:else}
					<span>немає heartbeat</span>
				{/if}
			</div>
		</article>
		<article class="card">
			<div class="muted">Бак</div>
			<div
				class="metric"
				class:ok={overview.automaton.online && overview.automaton.tank === 'full'}
				class:warn={overview.automaton.online && overview.automaton.tank === 'mid'}
				class:bad={overview.automaton.online && overview.automaton.tank === 'empty'}
			>
				{tankLabel(overview)}
			</div>
			<div class="muted">
				{#if !overview.automaton.online}
					немає даних
				{:else if overview.automaton.tank === 'full'}
					верхній рівень
				{:else if overview.automaton.tank === 'empty'}
					нижній рівень
				{:else}
					між датчиками
				{/if}
			</div>
		</article>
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

	.metric.ok {
		color: var(--ok);
	}

	.metric.warn {
		color: var(--warn);
	}

	.metric.bad {
		color: var(--danger);
	}

	.flags {
		display: flex;
		flex-wrap: wrap;
		gap: 0.65rem;
	}

	.warn-text {
		color: var(--warn);
	}

	h2 {
		margin: 0 0 0.75rem;
		font-size: 1.2rem;
	}

	@media (min-width: 1100px) {
		:global(.grid.cols-5) {
			grid-template-columns: repeat(5, minmax(0, 1fr));
		}
	}
</style>
