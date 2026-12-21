import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mergeFieldError, validateLoginForm } from './loginRules.js'

const registration = { mode: 'register', username: '', inviteCode: '', password: '' }
const login = { mode: 'login', username: 'fixture_a', password: 'synthetic-password' }

test('empty registration reports all three fields together', () => {
  assert.deepEqual(validateLoginForm(registration), {
    errors: { username: '请输入用户名', inviteCode: '请输入注册码', password: '请输入密码' },
    first: 'username',
  })
})

test('a short username is reported even when the other fields are empty', () => {
  assert.deepEqual(validateLoginForm({ ...registration, username: 'ab' }), {
    errors: {
      username: '用户名至少 6 位，只能使用英文字母、数字或下划线',
      inviteCode: '请输入注册码',
      password: '请输入密码',
    },
    first: 'username',
  })
})

test('registration requires eight password characters and preserves spaces', () => {
  const form = { ...registration, username: '  user_1  ', inviteCode: 'test' }
  assert.deepEqual(validateLoginForm({ ...form, password: 'abcdefg' }), {
    errors: { password: '密码至少 8 位' }, first: 'password',
  })
  assert.deepEqual(validateLoginForm({ ...form, password: 'abcdefg ' }), { errors: {}, first: null })
})

test('the recovery fixture can log in', () => {
  assert.deepEqual(validateLoginForm(login), { errors: {}, first: null })
})

test('login ignores the invitation and only requires a nonempty password', () => {
  assert.deepEqual(validateLoginForm({ ...login, inviteCode: '  ', password: 'x' }), { errors: {}, first: null })
  assert.deepEqual(validateLoginForm({ ...login, password: '' }), {
    errors: { password: '请输入密码' }, first: 'password',
  })
})

test('login also checks trimmed usernames for length and allowed characters', () => {
  assert.equal(validateLoginForm({ ...login, username: '   ' }).errors.username, '请输入用户名')
  for (const username of ['  ab  ', 'fixture-a']) {
    assert.equal(validateLoginForm({ ...login, username }).errors.username, '用户名至少 6 位，只能使用英文字母、数字或下划线')
  }
})

test('registration selects the first invalid input in DOM order', () => {
  const named = { ...registration, username: 'fixture_a', inviteCode: '  ' }
  assert.equal(validateLoginForm(registration).first, 'username')
  assert.equal(validateLoginForm(named).first, 'inviteCode')
  assert.equal(validateLoginForm({ ...named, inviteCode: 'test' }).first, 'password')
})

test('editing a field without an error does not introduce one', () => {
  const previous = { password: '请输入密码' }
  assert.equal(mergeFieldError(previous, 'username', '请输入用户名'), previous)
  assert.deepEqual(previous, { password: '请输入密码' })
})

test('editing an invalid field updates its existing message', () => {
  const previous = { inviteCode: '请输入注册码', password: '请输入密码' }
  assert.deepEqual(mergeFieldError(previous, 'password', '密码至少 8 位'), {
    inviteCode: '请输入注册码', password: '密码至少 8 位',
  })
})

test('fixing a field clears only its error and further edits wait for submission', () => {
  const { errors } = validateLoginForm(registration)
  const updated = mergeFieldError(errors, 'username', undefined)
  assert.deepEqual(updated, { inviteCode: '请输入注册码', password: '请输入密码' })
  assert.equal(mergeFieldError(updated, 'username', '请输入用户名'), updated)
})

test('updating or clearing an error does not mutate the previous errors', () => {
  const previous = Object.freeze({ password: '请输入密码' })
  assert.deepEqual(mergeFieldError(previous, 'password', '密码至少 8 位'), { password: '密码至少 8 位' })
  assert.deepEqual(mergeFieldError(previous, 'password', undefined), {})
  assert.deepEqual(previous, { password: '请输入密码' })
})
