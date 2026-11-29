<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type Me, type Settings } from '#lib/api';

	let me = $state<Me | null>(null);
	let form = $state<Settings>({
		pulses_per_litre: 450,
		dose_litres: 1,
		heat_on_c: 5,
		heat_off_c: 8
	});
	let message = $state('');
	let error = $state('');
	let busy = $state(false);

	onMount(async () => {
		me = await api.me();
		form = await api.settings();
	});

	async function save(event: Event) {
		event.preventDefault();
		busy = true;
		error = '';
		message = '';
		try {
			form = await api.saveSettings(form);
			message = 'Збережено';
		} catch (exc) {
			error = exc instanceof Error ? exc.message : String(exc);
		} finally {
			busy = false;
		}
	}
</script>

<section class="card">
	<h1>Налаштування</h1>
	{#if me && !me.can_edit_settings}
		<p class="muted">Роль <strong>{me.role}</strong> має лише перегляд.</p>
	{/if}
	<form class="grid cols-2" onsubmit={save}>
		<label>
			<span>Імпульсів на літр</span>
			<input type="number" min="1" bind:value={form.pulses_per_litre} disabled={!me?.can_edit_settings} />
		</label>
		<label>
			<span>Доза, л</span>
			<input type="number" min="0.01" step="0.01" bind:value={form.dose_litres} disabled={!me?.can_edit_settings} />
		</label>
		<label>
			<span>Нагрів увімк., °C</span>
			<input type="number" step="0.1" bind:value={form.heat_on_c} disabled={!me?.can_edit_settings} />
		</label>
		<label>
			<span>Нагрів вимк., °C</span>
			<input type="number" step="0.1" bind:value={form.heat_off_c} disabled={!me?.can_edit_settings} />
		</label>
		{#if me?.can_edit_settings}
			<div class="actions">
				<button disabled={busy}>{busy ? 'Збереження…' : 'Зберегти'}</button>
			</div>
		{/if}
	</form>
	{#if message}<p>{message}</p>{/if}
	{#if error}<p class="error">{error}</p>{/if}
</section>

<style>
	h1 {
		margin-top: 0;
	}

	label {
		display: grid;
		gap: 0.35rem;
	}

	label span {
		color: var(--muted);
	}

	.actions {
		grid-column: 1 / -1;
	}
</style>
