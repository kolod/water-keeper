<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { api, type Me, type Settings } from '#lib/api';

	let me = $state<Me | null>(null);
	let form = $state<Settings>({
		pulses_per_litre: 450,
		dose_litres: 1,
		heat_on_c: 5,
		heat_off_c: 8,
		applied: true
	});
	let message = $state('');
	let error = $state('');
	let busy = $state(false);
	let pollId: ReturnType<typeof setInterval> | null = null;

	function stopPoll() {
		if (pollId !== null) {
			clearInterval(pollId);
			pollId = null;
		}
	}

	function applyView(view: Settings) {
		const wasPending = form.applied === false;
		form = view;
		if (view.applied) {
			stopPoll();
			if (wasPending) {
				message = 'Збережено і підхоплено';
			}
		}
	}

	function startPoll() {
		stopPoll();
		pollId = setInterval(async () => {
			try {
				applyView(await api.settings());
			} catch {
				/* keep waiting */
			}
		}, 1000);
	}

	onMount(async () => {
		me = await api.me();
		applyView(await api.settings());
		if (!form.applied) {
			startPoll();
		}
	});

	onDestroy(stopPoll);

	async function save(event: Event) {
		event.preventDefault();
		busy = true;
		error = '';
		message = '';
		try {
			applyView(await api.saveSettings(form));
			message = form.applied ? 'Збережено і підхоплено' : 'Збережено';
			if (!form.applied) {
				startPoll();
			}
		} catch (exc) {
			error = exc instanceof Error ? exc.message : String(exc);
		} finally {
			busy = false;
		}
	}
</script>

{#if !form.applied}
	<div class="banner" role="status">
		<svg class="mark" viewBox="0 0 24 24" aria-hidden="true">
			<path
				fill="currentColor"
				d="M12 2.5 1.8 21h20.4L12 2.5Zm0 5.2c.6 0 1 .5 1 1.1v5.2c0 .6-.4 1.1-1 1.1s-1-.5-1-1.1V8.8c0-.6.4-1.1 1-1.1Zm0 9.3a1.2 1.2 0 1 1 0 2.4 1.2 1.2 0 0 1 0-2.4Z"
			/>
		</svg>
		<span>Автомат ще не підхопив нові параметри</span>
	</div>
{/if}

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

	.banner {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		margin-bottom: 1rem;
		padding: 0.85rem 1rem;
		border: 1px solid color-mix(in srgb, var(--warn) 45%, var(--line));
		border-radius: var(--radius);
		background: color-mix(in srgb, var(--warn) 16%, var(--bg-elevated));
		color: var(--text);
	}

	.mark {
		width: 1.45rem;
		height: 1.45rem;
		flex: 0 0 auto;
		color: var(--warn);
	}
</style>
