<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { api, type Role, type UserRow } from '#lib/api';

	let users = $state<UserRow[]>([]);
	let username = $state('');
	let password = $state('');
	let role = $state<Role>('user');
	let error = $state('');
	let message = $state('');

	async function refresh() {
		users = await api.users();
	}

	onMount(async () => {
		const me = await api.me();
		if (!me.can_manage_users) {
			goto('/');
			return;
		}
		await refresh();
	});

	async function createUser(event: Event) {
		event.preventDefault();
		error = '';
		message = '';
		try {
			await api.createUser({ username, password, role });
			username = '';
			password = '';
			role = 'user';
			message = 'Користувача створено';
			await refresh();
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
</script>

<section class="card">
	<h1>Користувачі</h1>
	<p class="muted">Лише адмін може створювати користувачів і змінювати рівень доступу.</p>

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
					<td><button class="secondary" onclick={() => removeUser(user)}>Видалити</button></td>
				</tr>
			{/each}
		</tbody>
	</table>
</section>

<section class="card" style="margin-top: 1rem">
	<h2>Новий користувач</h2>
	<form class="grid cols-2" onsubmit={createUser}>
		<label>
			<span>Логін</span>
			<input bind:value={username} required />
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
		<div class="actions"><button>Створити</button></div>
	</form>
	{#if message}<p>{message}</p>{/if}
	{#if error}<p class="error">{error}</p>{/if}
</section>

<style>
	h1,
	h2 {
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
		display: flex;
		align-items: end;
	}
</style>
