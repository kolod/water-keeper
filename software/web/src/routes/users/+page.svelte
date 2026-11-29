<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { api, type BannedIp, type Me, type Role, type UserRow } from '#lib/api';

	let me = $state<Me | null>(null);
	let users = $state<UserRow[]>([]);
	let bans = $state<BannedIp[]>([]);
	let username = $state('');
	let password = $state('');
	let role = $state<Role>('user');
	let myPassword = $state('');
	let myPassword2 = $state('');
	let showCreate = $state(false);
	let createBusy = $state(false);
	let error = $state('');
	let message = $state('');

	async function refresh() {
		[users, bans] = await Promise.all([api.users(), api.bans()]);
	}

	onMount(async () => {
		me = await api.me();
		if (!me?.can_manage_users) {
			goto('/');
			return;
		}
		await refresh();
	});

	function openCreate() {
		username = '';
		password = '';
		role = 'user';
		error = '';
		showCreate = true;
	}

	function closeCreate() {
		showCreate = false;
		createBusy = false;
	}

	async function createUser(event: Event) {
		event.preventDefault();
		error = '';
		message = '';
		createBusy = true;
		try {
			await api.createUser({ username, password, role });
			message = 'Користувача створено';
			closeCreate();
			await refresh();
		} catch (exc) {
			error = exc instanceof Error ? exc.message : String(exc);
			createBusy = false;
		}
	}

	async function changeMyPassword(event: Event) {
		event.preventDefault();
		error = '';
		message = '';
		if (!me) return;
		if (myPassword.length < 1) {
			error = 'Пароль не може бути порожнім';
			return;
		}
		if (myPassword !== myPassword2) {
			error = 'Паролі не збігаються';
			return;
		}
		try {
			await api.updateUser(me.id, { password: myPassword });
			myPassword = '';
			myPassword2 = '';
			message = 'Пароль змінено';
		} catch (exc) {
			error = exc instanceof Error ? exc.message : String(exc);
		}
	}

	async function changeRole(user: UserRow, next: Role) {
		error = '';
		try {
			await api.updateUser(user.id, { role: next });
			await refresh();
		} catch (exc) {
			error = exc instanceof Error ? exc.message : String(exc);
		}
	}

	async function setPassword(user: UserRow) {
		const next = prompt(`Новий пароль для ${user.username}:`);
		if (next === null) return;
		if (!next) {
			error = 'Пароль не може бути порожнім';
			return;
		}
		error = '';
		message = '';
		try {
			await api.updateUser(user.id, { password: next });
			message = `Пароль для ${user.username} оновлено`;
		} catch (exc) {
			error = exc instanceof Error ? exc.message : String(exc);
		}
	}

	async function removeUser(user: UserRow) {
		if (!confirm(`Видалити ${user.username}?`)) return;
		error = '';
		try {
			await api.deleteUser(user.id);
			await refresh();
		} catch (exc) {
			error = exc instanceof Error ? exc.message : String(exc);
		}
	}

	async function unban(ip: string) {
		error = '';
		try {
			await api.unban(ip);
			message = `IP ${ip} розбанено`;
			await refresh();
		} catch (exc) {
			error = exc instanceof Error ? exc.message : String(exc);
		}
	}

	function formatTs(value: string | null): string {
		if (!value) return '—';
		try {
			return new Date(value).toLocaleString();
		} catch {
			return value;
		}
	}

	function onDialogKey(event: KeyboardEvent) {
		if (event.key === 'Escape') closeCreate();
	}
</script>

<svelte:window onkeydown={showCreate ? onDialogKey : undefined} />

<section class="card">
	<h1>Мій пароль</h1>
	<form class="grid cols-2" onsubmit={changeMyPassword}>
		<label>
			<span>Новий пароль</span>
			<input type="password" bind:value={myPassword} autocomplete="new-password" required />
		</label>
		<label>
			<span>Ще раз</span>
			<input type="password" bind:value={myPassword2} autocomplete="new-password" required />
		</label>
		<div class="actions"><button>Змінити пароль</button></div>
	</form>
</section>

<section class="card" style="margin-top: 1rem">
	<div class="head">
		<div>
			<h2>Користувачі</h2>
			<p class="muted">Лише адмін може створювати користувачів і змінювати рівень доступу.</p>
		</div>
		<button type="button" onclick={openCreate}>Додати</button>
	</div>

	{#if message}<p>{message}</p>{/if}
	{#if error && !showCreate}<p class="error">{error}</p>{/if}

	<table>
		<thead>
			<tr><th>Ім'я</th><th>Роль</th><th></th></tr>
		</thead>
		<tbody>
			{#each users as user}
				<tr>
					<td>{user.username}</td>
					<td>
						<select
							value={user.role}
							onchange={(e) => changeRole(user, (e.currentTarget as HTMLSelectElement).value as Role)}
						>
							<option value="admin">admin</option>
							<option value="service">service</option>
							<option value="user">user</option>
						</select>
					</td>
					<td class="row-actions">
						<button class="secondary" onclick={() => setPassword(user)}>Пароль</button>
						<button class="secondary" onclick={() => removeUser(user)}>Видалити</button>
					</td>
				</tr>
			{/each}
		</tbody>
	</table>
</section>

<section class="card" style="margin-top: 1rem">
	<h2>Забанені IP</h2>
	<p class="muted">
		Після 10 невдалих спроб входу IP блокується на добу; між спробами — пауза 30 с.
	</p>
	{#if bans.length === 0}
		<p class="muted">Активних банів немає</p>
	{:else}
		<table>
			<thead>
				<tr><th>IP</th><th>Спроб</th><th>Остання</th><th>До</th><th></th></tr>
			</thead>
			<tbody>
				{#each bans as ban}
					<tr>
						<td>{ban.ip}</td>
						<td>{ban.fail_count}</td>
						<td>{formatTs(ban.last_fail_at)}</td>
						<td>{formatTs(ban.banned_until)}</td>
						<td>
							<button class="secondary" onclick={() => unban(ban.ip)}>Розбанити</button>
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
	{/if}
</section>

{#if showCreate}
	<!-- svelte-ignore a11y_click_events_have_key_events a11y_no_static_element_interactions -->
	<div class="backdrop" onclick={closeCreate}>
		<!-- svelte-ignore a11y_click_events_have_key_events a11y_no_static_element_interactions -->
		<div
			class="dialog card"
			role="dialog"
			aria-modal="true"
			aria-labelledby="create-user-title"
			onclick={(e) => e.stopPropagation()}
		>
			<h2 id="create-user-title">Новий користувач</h2>
			<form class="grid" onsubmit={createUser}>
				<label>
					<span>Логін</span>
					<input bind:value={username} required autofocus />
				</label>
				<label>
					<span>Пароль</span>
					<input type="password" bind:value={password} required />
				</label>
				<label>
					<span>Роль</span>
					<select bind:value={role}>
						<option value="admin">admin</option>
						<option value="service">service</option>
						<option value="user">user</option>
					</select>
				</label>
				{#if error}<p class="error">{error}</p>{/if}
				<div class="dialog-actions">
					<button type="button" class="secondary" onclick={closeCreate}>Скасувати</button>
					<button disabled={createBusy}>{createBusy ? 'Створення…' : 'Створити'}</button>
				</div>
			</form>
		</div>
	</div>
{/if}

<style>
	h1,
	h2 {
		margin-top: 0;
	}

	.head {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		gap: 0.75rem;
		align-items: start;
		margin-bottom: 0.75rem;
	}

	.head h2 {
		margin-bottom: 0.25rem;
	}

	.head .muted {
		margin: 0;
	}

	label {
		display: grid;
		gap: 0.35rem;
	}

	label span {
		color: var(--muted);
	}

	.actions {
		display: flex;
		align-items: end;
	}

	.row-actions {
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem;
		justify-content: end;
	}

	.backdrop {
		position: fixed;
		inset: 0;
		z-index: 40;
		display: grid;
		place-items: center;
		padding: 1rem;
		background: color-mix(in srgb, #02080a 72%, transparent);
	}

	.dialog {
		width: min(100%, 420px);
		margin: 0;
	}

	.dialog-actions {
		display: flex;
		flex-wrap: wrap;
		gap: 0.65rem;
		justify-content: end;
	}
</style>
