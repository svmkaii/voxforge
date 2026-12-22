import { expect, test } from '@playwright/test';

const session = '/#token=browser-test-session-' + 'a'.repeat(32);

test('local application boots, persists settings, and reports unavailable hardware', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(session);
  await expect(page.getByText('Service local connecté')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Choisissez votre voix' })).toBeVisible();
  await page.getByRole('button', { name: 'Settings', exact: true }).click();
  await page.getByLabel('Taille du bloc').selectOption('2048');
  await page.getByRole('button', { name: 'Enregistrer', exact: true }).click();
  await expect(page.getByText('Profil par défaut enregistré.')).toBeVisible();
  await page.reload();
  await expect(page.getByText('Service local connecté')).toBeVisible();
  await page.getByRole('button', { name: 'Settings', exact: true }).click();
  await expect(page.getByLabel('Taille du bloc')).toHaveValue('2048');
  await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
  await page.getByRole('button', { name: 'Activer la transformation', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('Périphérique input absent');
  await expect(page.getByRole('button', { name: 'Activer la transformation', exact: true })).toBeVisible();
  expect(errors).toEqual([]);
  await page.screenshot({ path: '.local/browser-results/dashboard.png', fullPage: true });
});

test('library import requires provenance, with no invented voices', async ({ page }) => {
  await page.goto(session);
  await expect(page.getByText('Service local connecté')).toBeVisible();
  await page.getByRole('button', { name: 'Voice Library', exact: true }).click();
  await expect(page.getByText('Votre bibliothèque commence ici')).toBeVisible();
  await page.getByRole('button', { name: 'Importer un modèle', exact: true }).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Valider et importer' })).toBeDisabled();
  await page.getByRole('button', { name: 'Fermer', exact: true }).click();
  await expect(page.getByRole('dialog')).not.toBeVisible();
});

test('diagnostics execute a real CPU ONNX request and leave GPU measurements unknown', async ({ page }) => {
  await page.goto(session);
  await expect(page.getByText('Service local connecté')).toBeVisible();
  await page.getByRole('button', { name: 'Performance', exact: true }).click();
  await page.getByRole('button', { name: 'Analyser cet ordinateur', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Tester CPU (opération ONNX)' })).toBeVisible();
  await page.getByRole('button', { name: 'Tester CPU (opération ONNX)' }).click();
  await expect(page.getByRole('status')).toContainText('Une opération Add exécutée');
  await expect(page.getByText('Utilisation GPU / VRAM')).toBeVisible();
});
