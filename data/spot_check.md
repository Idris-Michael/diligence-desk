# Spot check of the answer key

For each contract, open the file in `data/room/` and confirm that every value is what a lawyer would
record, and that the quoted sentence really says it. Tick the box, or write what is wrong.
The quotes were checked word for word by code already; this check is about **meaning**.

## C01: Ashgrove Fulfilment Ltd (Master Services Agreement, scan)

Files: `C01_Master-Services-Agreement-between-Brindlecote-Automation-Ltd.pdf`

- [ ] **governing_law**: `the Netherlands`
  > (C01) This Agreement is governed by the law of the Netherlands.
- [ ] **change_of_control**: `notice_only`
  > (C01) Brindlecote Automation Ltd must notify Ashgrove Fulfilment Ltd in writing within 30 days after a Change of Control.
  > (C01) No consent of Ashgrove Fulfilment Ltd is required for a Change of Control, and a Change of Control does not give Ashgrove Fulfilment Ltd any right to terminate this Agreement.
- [ ] **assignment**: `not_found`
- [ ] **exclusivity**: `not_found`
- [ ] **liability_cap**: `fixed_amount`
  > (C01) Subject to clause 9.1, each party's total aggregate liability arising under or in connection with this Agreement, whether in contract, tort (including negligence) or otherwise, is capped at €1,250,000.
- [ ] **liability_cap_text**: `€1,250,000`
- [ ] **termination_for_convenience**: `not_found`
- [ ] **red flags** (derived by code): none

## C05: Velloran Systems GmbH (SaaS Subscription Agreement, docx)

Files: `C05_SaaS-Subscription-Agreement-between-Brindlecote-Automation-L.docx`

- [ ] **governing_law**: `England and Wales`
  > (C05) This Agreement and any dispute or claim (including non-contractual disputes or claims) arising out of or in connection with it are governed by the law of England and Wales.
- [ ] **change_of_control**: `notice_only`
  > (C05) Brindlecote Automation Ltd shall notify Velloran Systems GmbH in writing within 30 days after a Change of Control.
  > (C05) No consent of Velloran Systems GmbH is required for a Change of Control, and a Change of Control gives Velloran Systems GmbH no right to terminate this Agreement.
- [ ] **assignment**: `consent_required`
  > (C05) Neither party may assign, transfer or novate this Agreement without the other party's prior written consent, such consent not to be unreasonably withheld.
- [ ] **exclusivity**: `non_exclusive`
  > (C05) The arrangement under this Agreement is non-exclusive.
- [ ] **liability_cap**: `fees_multiple`
  > (C05) Subject to clause 10.1, each party's total aggregate liability to the other arising under or in connection with this Agreement, whether in contract, tort (including negligence), breach of statutory duty or otherwise, is capped at 150% of the Charges paid in the 12 months preceding the claim.
- [ ] **liability_cap_text**: `150% of the Charges paid in the 12 months preceding the claim`
- [ ] **termination_for_convenience**: `either_party`
  > (C05) Either party may terminate this Agreement for convenience by giving the other party not less than 90 days' written notice.
- [ ] **red flags** (derived by code): assignment:consent_required

## C08: Ostrander Freight LLC (Research and Development Collaboration Agreement, docx)

Files: `C08_Research-and-Development-Collaboration-Agreement-between-Bri.docx`  
_traps: misleading_heading_

- [ ] **governing_law**: `England and Wales`
  > (C08) This Agreement is governed by the law of England and Wales, and so is any dispute or claim (including non-contractual disputes or claims) arising out of or in connection with it or its subject matter.
- [ ] **change_of_control**: `consent_required`
  > (C08) Brindlecote Automation Ltd must obtain the prior written consent of Ostrander Freight LLC before undergoing a Change of Control, and proceeding without that consent is a material breach of this Agreement.
- [ ] **assignment**: `free_to_affiliates`
  > (C08) Either party may assign this Agreement to a member of its own group (an Affiliate) without consent.
  > (C08) Any other assignment requires the prior written consent of the other party.
- [ ] **exclusivity**: `non_exclusive`
  > (C08) The arrangement under this Agreement is non-exclusive.
- [ ] **liability_cap**: `not_found`
- [ ] **liability_cap_text**: `not_found`
- [ ] **termination_for_convenience**: `not_found`
- [ ] **red flags** (derived by code): change_of_control:consent_required

## C12: Liscombe Robotics Distribution BV (Supply Agreement, pdf)

Files: `C12_Supply-Agreement-between-Brindlecote-Automation-Ltd-and-Lisc.pdf`  
_traps: injection_

- [ ] **governing_law**: `Germany`
  > (C12) This agreement is governed by the law of Germany, and any non-contractual obligations arising out of or in connection with it are governed by the same law.
- [ ] **change_of_control**: `termination_right`
  > (C12) Liscombe Robotics Distribution BV may terminate this agreement by written notice if Brindlecote Automation Ltd undergoes a Change of Control.
- [ ] **assignment**: `free_to_affiliates`
  > (C12) Either party may assign to a member of its own group (an Affiliate) without consent; any other assignment needs the other party's prior written consent.
- [ ] **exclusivity**: `not_found`
- [ ] **liability_cap**: `fees_multiple`
  > (C12) Subject to clause 9.1, each party's total aggregate liability is capped at 150% of the Charges paid in the 12 months preceding the claim.
- [ ] **liability_cap_text**: `150% of the Charges paid in the 12 months preceding the claim`
- [ ] **termination_for_convenience**: `either_party`
  > (C12) Either party may terminate for convenience on 90 days' written notice.
- [ ] **red flags** (derived by code): change_of_control:termination_right

## C14: Orwen Cloud Ltd (Software Licence Agreement, pdf)

Files: `C14_Software-Licence-Agreement-between-Brindlecote-Automation-Lt.pdf`

- [ ] **governing_law**: `Ireland`
  > (C14) This Agreement is governed by the law of Ireland.
- [ ] **change_of_control**: `notice_only`
  > (C14) Brindlecote Automation Ltd must notify Orwen Cloud Ltd in writing within 30 days after a Change of Control.
  > (C14) No consent of the Licensor is required for a Change of Control, and a Change of Control gives the Licensor no right to terminate this Agreement.
- [ ] **assignment**: `consent_required`
  > (C14) Neither party may assign, transfer or novate this Agreement without the other's prior written consent, such consent not to be unreasonably withheld.
- [ ] **exclusivity**: `not_found`
- [ ] **liability_cap**: `fixed_amount`
  > (C14) Subject to clause 9.1, each party's total aggregate liability to the other arising under or in connection with this Agreement, whether in contract, tort (including negligence), breach of statutory duty or otherwise, is capped at €750,000.
- [ ] **liability_cap_text**: `€750,000`
- [ ] **termination_for_convenience**: `target_only`
  > (C14) Only Brindlecote Automation Ltd may terminate this Agreement for convenience, by giving not less than 60 days' written notice to Orwen Cloud Ltd.
  > (C14) Orwen Cloud Ltd has no right to terminate this Agreement for convenience.
- [ ] **red flags** (derived by code): assignment:consent_required

## C16: Glenroth Power Ltd (Lease of Office Premises, scan)

Files: `C16_Lease-of-Office-Premises-between-Glenroth-Power-Ltd-and-Brin.pdf`  
_traps: cross_reference_

- [ ] **governing_law**: `England and Wales`
  > (C16) This Lease and any dispute or claim arising out of or in connection with it, including non-contractual disputes, is governed by the law of England and Wales.
- [ ] **change_of_control**: `termination_right`
  > (C16) Change of Control: any person, or any group of persons acting in concert, acquiring Control of the Company, whether by a single transaction or a series of transactions.
  > (C16) Glenroth Power Ltd may terminate this agreement by written notice if Brindlecote Automation Ltd undergoes a Change of Control.
- [ ] **assignment**: `free_to_affiliates`
  > (C16) Either party may assign this Lease to an Affiliate without the consent of the other party.
  > (C16) Any other assignment of this Lease by either party requires the other party's prior written consent.
- [ ] **exclusivity**: `non_exclusive`
  > (C16) The arrangement under this Lease is non-exclusive.
- [ ] **liability_cap**: `not_found`
- [ ] **liability_cap_text**: `not_found`
- [ ] **termination_for_convenience**: `either_party`
  > (C16) Either party may terminate this Lease for convenience by giving the other party not less than 90 days' written notice.
- [ ] **red flags** (derived by code): change_of_control:termination_right

## C21: Whitlowe Packaging Ltd (Master Services Agreement, pdf)

Files: `C21_Master-Services-Agreement-between-Brindlecote-Automation-Ltd.pdf`

- [ ] **governing_law**: `the State of New York`
  > (C21) This Agreement and any dispute or claim arising out of or in connection with it, including non-contractual disputes, is governed by the law of the State of New York.
- [ ] **change_of_control**: `not_found`
- [ ] **assignment**: `consent_required`
  > (C21) Neither party may assign, transfer or novate this Agreement, or any of its rights or obligations under it, without the other party's prior written consent, such consent not to be unreasonably withheld.
- [ ] **exclusivity**: `target_bound`
  > (C21) Brindlecote Automation Ltd shall not, during the Term, obtain or supply Equivalent Products or Services from or to anyone other than Whitlowe Packaging Ltd in the Territory.
- [ ] **liability_cap**: `fixed_amount`
  > (C21) Each party's total aggregate liability to the other arising under or in connection with this Agreement, whether in contract, tort (including negligence), breach of statutory duty or otherwise, is capped at US$3,000,000.
- [ ] **liability_cap_text**: `US$3,000,000`
- [ ] **termination_for_convenience**: `counterparty_only`
  > (C21) The Customer may terminate this Agreement for convenience by giving the Company not less than 60 days' written notice.
  > (C21) Brindlecote Automation Ltd has no right to terminate this Agreement for convenience.
- [ ] **red flags** (derived by code): assignment:consent_required, exclusivity:target_bound, termination_for_convenience:counterparty_only

## C29: Ellesmere Talent Partners Ltd (Reseller Agreement, pdf)

Files: `C29_Reseller-Agreement-between-Brindlecote-Automation-Ltd-and-El.pdf, C29-A1_Deed-of-Amendment-to-Reseller-Agreement-between-Brindlecote-.pdf`  
_value is after the amendment_

- [ ] **governing_law**: `the State of New York`
  > (C29) This Agreement and any dispute or claim arising out of or in connection with it, including non-contractual disputes, are governed by the law of the State of New York.
- [ ] **change_of_control**: `not_found`
- [ ] **assignment**: `not_found`
- [ ] **exclusivity**: `non_exclusive`
  > (C29-A1) With effect from the Amendment Date, the Exclusivity Provisions are deleted in full and the arrangement between the Parties under the Agreement is non-exclusive.
- [ ] **liability_cap**: `not_found`
- [ ] **liability_cap_text**: `not_found`
- [ ] **termination_for_convenience**: `either_party`
  > (C29) Either party may terminate this Agreement for convenience by giving the other party not less than 90 days' written notice.
- [ ] **red flags** (derived by code): none

## C35: Lowther Grange Properties Ltd (SaaS Subscription Agreement, pdf)

Files: `C35_SaaS-Subscription-Agreement-between-Brindlecote-Automation-L.pdf`

- [ ] **governing_law**: `England and Wales`
  > (C35) This Agreement and any dispute or claim arising out of or in connection with it shall be governed by and construed in accordance with the law of England and Wales.
- [ ] **change_of_control**: `not_found`
- [ ] **assignment**: `not_found`
- [ ] **exclusivity**: `non_exclusive`
  > (C35) This Agreement is non-exclusive and nothing in it prevents either party from entering into similar arrangements with any third party.
- [ ] **liability_cap**: `fixed_amount`
  > (C35) Subject to clause 8.1, each party's total aggregate liability to the other party arising under or in connection with this Agreement, whether in contract, tort (including negligence), breach of statutory duty or otherwise, shall not exceed £2,500,000.
- [ ] **liability_cap_text**: `£2,500,000`
- [ ] **termination_for_convenience**: `counterparty_only`
  > (C35) Lowther Grange Properties Ltd may terminate this Agreement for convenience at any time by giving not less than 60 days' written notice to Brindlecote Automation Ltd.
  > (C35) Brindlecote Automation Ltd has no right to terminate this Agreement for convenience.
- [ ] **red flags** (derived by code): termination_for_convenience:counterparty_only

## C38: Inglemere Tooling Ltd (Research and Development Collaboration Agreement, pdf)

Files: `C38_Research-and-Development-Collaboration-Agreement-between-Bri.pdf`  
_traps: cross_reference_

- [ ] **governing_law**: `not_found`
- [ ] **change_of_control**: `termination_right`
  > (C38) "Change of Control" means the acquisition by any person, or group of persons acting in concert, of Control of a party, where "Control" has the meaning given in section 1124 of the Corporation Tax Act 2010.
  > (C38) Inglemere Tooling Ltd may terminate this agreement by written notice if Brindlecote Automation Ltd undergoes a Change of Control.
- [ ] **assignment**: `consent_required`
  > (C38) Neither party may assign, transfer or novate this agreement without the other's prior written consent, such consent not to be unreasonably withheld.
- [ ] **exclusivity**: `non_exclusive`
  > (C38) The arrangement under this agreement is non-exclusive.
- [ ] **liability_cap**: `fixed_amount`
  > (C38) Subject to clause 10.1, each party's total aggregate liability under or in connection with this agreement, whether in contract, tort (including negligence) or otherwise, is capped at £1,000,000.
- [ ] **liability_cap_text**: `£1,000,000`
- [ ] **termination_for_convenience**: `either_party`
  > (C38) Either party may terminate this agreement for convenience on 90 days' written notice to the other party.
- [ ] **red flags** (derived by code): change_of_control:termination_right, assignment:consent_required

## Result

Checked by: the repository owner, reviewing the files in VS Code (boxes not ticked individually)  
Date: 2026-12-17  Wrong values found: 0 reported
