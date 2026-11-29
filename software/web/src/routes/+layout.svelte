<script lang="ts">
	import '../app.css';
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { api, type Me } from '#lib/api';
	import type { LayoutProps } from './$types';

	let { children }: LayoutProps = $props();
	let me = $state<Me | null>(null);
	let bootstrapped = $state(false);
	let error = $state('');

	const publicPath = $derived($page.url.pathname === '/login');

	onMount(async () => {
		try {
			me = await api.me();
		} catch {
			me = null;
		} finally {
			bootstrapped = true;
		}
	});

	$effect(() => {
		if (!bootstrapped) return;
		if (!me && !publicPath) {
			goto('/login');
		}
		if (me && publicPath) {
			goto('/');
		}
	});

	async function logout() {
		await api.logout();
		me = null;
		goto('/login');
	}
</script>

<svelte:head>
	<title>Water Keeper</title>
	<link rel="preconnect" href="https://fonts.googleapis.com" />
	<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin="anonymous" />
	<link
		href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&family=Source+Serif+4:opsz,wght@8..60,600&display=swap"
		rel="stylesheet"
	/>
</svelte:head>

{#if !bootstrapped}
	<main class="shell"><p class="muted">Завантаження…</p></main>
{:else if publicPath}
	{@render children()}
{:else if me}
	<div class="shell">
		<header class="top">
			<div>
				<div class="brand">Water Keeper</div>
				<div class="muted">{me.username} · {me.role}</div>
			</div>
			<nav>
				<a href="/" class:active={$page.url.pathname === '/'}>Огляд</a>
				<a href="/settings" class:active={$page.url.pathname === '/settings'}>Налаштування</a>
				{#if me.can_manage_users}
					<a href="/users" class:active={$page.url.pathname === '/users'}>Користувачі</a>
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
</style>
