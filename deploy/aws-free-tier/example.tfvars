# Copy to terraform.tfvars (git ignores it) and fill in.
region        = "eu-north-1"
instance_type = "t3.small"

# Your own address, from https://checkip.amazonaws.com, followed by /32. Add a line per tester.
allowed_cidrs = ["203.0.113.7/32"]

# The site's name.
site_hostname = "app.engageducation.com"

# Host engageducation.com's DNS in Route 53 (about 0.50 USD a month), so it survives the
# DigitalOcean account being closed. README, "DNS". Leave empty to keep DNS where it is and
# create the `dns_record` output there by hand.
dns_zone = "engageducation.com"

# Records carried over from DigitalOcean so the current site keeps working while the
# nameservers move. Remove them (and apply) when the DigitalOcean server is shut down.
dns_records_kept = {
  ""    = ["134.209.246.54"]
  "www" = ["134.209.246.54"]
}

alert_email        = "you@example.org"
monthly_budget_usd = 25
