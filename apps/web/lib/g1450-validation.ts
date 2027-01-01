import type { G1450GeneratePayload, G1650BankDetails } from "@/lib/types";

function fieldIssue(label: string, value: string, minimumLength: number) {
  const trimmed = value.trim();
  if (!trimmed) {
    return label;
  }
  if (trimmed.length < minimumLength) {
    return `${label} (${minimumLength}+ characters)`;
  }
  return null;
}

export function getG1450PaymentFieldIssues(form: G1450GeneratePayload) {
  const cardDigits = form.credit_card_number.replace(/\D/g, "");
  return [
    fieldIssue("cardholder name", form.cardholder_name, 1),
    form.credit_card_type === "" ? "card type" : null,
    !cardDigits ? "card number" : cardDigits.length < 12 ? "card number (12+ digits)" : null,
    fieldIssue("expiration month", form.expiration_month, 1),
    fieldIssue("expiration year", form.expiration_year, 2),
    fieldIssue("CVV", form.security_code, 3),
    fieldIssue("billing street address", form.billing_address.street_1, 1),
    fieldIssue("billing city", form.billing_address.city, 1),
    fieldIssue("billing state", form.billing_address.state, 2),
    fieldIssue("billing ZIP code", form.billing_address.postal_code, 3),
  ].filter((value): value is string => Boolean(value));
}

export function getG1650PaymentFieldIssues(form: G1650BankDetails) {
  const routingDigits = form.routing_number.replace(/\D/g, "");
  const accountDigits = form.account_number.replace(/\D/g, "");
  return [
    form.account_ownership === "business"
      ? fieldIssue("business name", form.business_name, 1)
      : fieldIssue("account holder name", form.account_holder_name, 1),
    fieldIssue("bank name", form.bank_name, 1),
    routingDigits.length !== 9 ? "routing number (9 digits)" : null,
    accountDigits.length < 4 ? "account number (4+ digits)" : null,
  ].filter((value): value is string => Boolean(value));
}

export function formatFieldList(values: string[]) {
  return new Intl.ListFormat("en-US").format(values);
}
