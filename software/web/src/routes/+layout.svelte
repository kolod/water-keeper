<script lang="ts">
	import '../app.css';
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api, type AutomatonStatus, type Me } from '#lib/api';
	import type { LayoutProps } from './$types';

	let { children }: LayoutProps = $props();
	let me = $state<Me | null>(null);
	let automaton = $state<AutomatonStatus | null>(null);
	let bootstrapped = $state(false);
	let resolvingSession = $state(false);
	let error = $state('');

	const publicPath = $derived(page.url.pathname === '/login');

	async function loadMe(): Promise<Me | null> {
		try {
			return await api.me();
		} catch {
			return null;
		}
	}

	async function refreshAutomaton() {
		if (!me || publicPath) {
			automaton = null;
			return;
		}
		try {
			automaton = await api.automaton();
		} catch {
			automaton = null;
		}
	}

	onMount(() => {
		const id = setInterval(() => {
			if (me && !publicPath) refreshAutomaton();
		}, 5000);
		return () => clearInterval(id);
	});

	$effect(() => {
		const path = page.url.pathname;
		const onLogin = path === '/login';

		let cancelled = false;
		(async () => {
			if (!bootstrapped) {
				resolvingSession = true;
				me = await loadMe();
				if (cancelled) return;
				bootstrapped = true;
				resolvingSession = false;
			}

			if (onLogin) {
				if (me) {
					goto('/');
				}
				return;
			}

			if (me) {
				refreshAutomaton();
				return;
			}

			// Just logged in: cookie exists but layout `me` is still null — reload session.
			resolvingSession = true;
			const user = await loadMe();
			if (cancelled) return;
			resolvingSession = false;
			if (user) {
				me = user;
				refreshAutomaton();
			} else {
				goto('/login');
			}
		})();

		return () => {
			cancelled = true;
		};
	});

	async function logout() {
		await api.logout();
		me = null;
		goto('/login');
	}
</script>

<svelte:head>
	<title>Water Keeper</title>
</svelte:head>

{#if !bootstrapped || (resolvingSession && !publicPath && !me)}
	<main class="shell"><p class="muted">Завантаження…</p></main>
{:else if publicPath}
	{@render children()}
{:else if me}
	<div class="shell">
		<header class="top">
			<div>
				<div class="brand">Water Keeper</div>
				<div class="muted">
					{me.username} · {me.role}
					{#if automaton}
						·
						<span
							class="pulse"
							class:ok={automaton.online && automaton.board_ok}
							class:warn={automaton.online && !automaton.board_ok}
							class:bad={!automaton.online}
						>
							{#if !automaton.online}
								автомат офлайн
							{:else if !automaton.board_ok}
								плата недоступна
							{:else if automaton.paused}
								автомат: пауза
							{:else if automaton.low_water}
								автомат: немає води
							{:else if automaton.dose_pulses > 0}
								автомат: видача
							{:else}
								автомат онлайн
							{/if}
						</span>
					{/if}
				</div>
			</div>
			<nav>
				<a href="/" class:active={page.url.pathname === '/'}>Огляд</a>
				<a href="/settings" class:active={page.url.pathname === '/settings'}>Налаштування</a>
				{#if me.can_manage_users}
					<a href="/users" class:active={page.url.pathname === '/users'}>Користувачі</a>
				{/if}
				<button class="secondary" onclick={logout}>Вийти</button>
			</nav>
		</header>
		{#if error}<p class="error">{error}</p>{/if}
		{@render children()}
	</div>
{/if}

<style>
	.shell {
		max-width: 1100px;
		margin: 0 auto;
		padding: 1.25rem 1rem 2.5rem;
	}

	.top {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		gap: 1rem;
		align-items: end;
		margin-bottom: 1.5rem;
		padding-bottom: 1rem;
		border-bottom: 1px solid var(--line);
	}

	.brand {
		font-size: 1.8rem;
		line-height: 1.1;
	}

	nav {
		display: flex;
		flex-wrap: wrap;
		gap: 0.75rem;
		align-items: center;
	}

	nav a {
		color: var(--muted);
		padding: 0.35rem 0.2rem;
		border-bottom: 2px solid transparent;
	}

	nav a.active {
		color: var(--text);
		border-bottom-color: var(--accent);
	}

	.pulse.ok {
		color: var(--ok);
	}

	.pulse.warn {
		color: var(--warn);
	}

	.pulse.bad {
		color: var(--danger);
	}
</style>
