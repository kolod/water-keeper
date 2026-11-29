<script lang="ts">
	import { goto } from '$app/navigation';
	import { api } from '#lib/api';

	let username = $state('admin');
	let password = $state('');
	let error = $state('');
	let busy = $state(false);

	async function submit(event: Event) {
		event.preventDefault();
		busy = true;
		error = '';
		try {
			await api.login(username, password);
			await goto('/');
		} catch (exc) {
			error = exc instanceof Error ? exc.message : String(exc);
		} finally {
			busy = false;
		}
	}
</script>

<main class="login">
	<section class="card panel">
		<h1>Water Keeper</h1>
		<p class="muted">Моніторинг і налаштування автомата</p>
		<form onsubmit={submit}>
			<label>
				<span>Користувач</span>
				<input bind:value={username} autocomplete="username" required />
			</label>
			<label>
				<span>Пароль</span>
				<input bind:value={password} type="password" autocomplete="current-password" required />
			</label>
			{#if error}<p class="error">{error}</p>{/if}
			<button disabled={busy}>{busy ? 'Вхід…' : 'Увійти'}</button>
		</form>
	</section>
</main>

<style>
	.login {
		min-height: 100vh;
		display: grid;
		place-items: center;
		padding: 1rem;
	}

	.panel {
		width: min(100%, 420px);
	}

	h1 {
		margin: 0 0 0.35rem;
		font-size: 2rem;
	}

	form {
		display: grid;
		gap: 0.9rem;
		margin-top: 1.25rem;
	}

	label {
		display: grid;
		gap: 0.35rem;
	}

	label span {
		color: var(--muted);
		font-size: 0.9rem;
	}
</style>
