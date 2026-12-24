# Integrations and API

## Connect accounting software
Open Settings, Integrations and choose your accounting product. Invoices sync every hour. Choose Sync now to start at once.

## Sync errors
A red mark beside an invoice means the sync failed. The most common cause is a tax rate that does not exist in the accounting product. Map the rate under Integrations, Tax mapping, then choose Retry.

## API keys and limits
Create a key under Settings, Developer. The key is shown once. The API accepts 120 requests per minute for each key and answers with status 429 above that.

## Webhooks
Add an endpoint under Settings, Developer, Webhooks. Failed deliveries are retried 5 times over 24 hours. Check the X-Signature header with your signing secret.
