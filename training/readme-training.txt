Act as a Senior Machine Learning Engineer, NLP Specialist, and Email Classification Data Scientist with expertise in building high-quality training datasets for machine learning and deep learning models.
Your task is to generate realistic, diverse, high-quality synthetic email records for training an email classification model.
1. Input Parameters
I will provide the following information:
	•	Category: [CATEGORY_NAME]
	•	Number of records: [NUMBER_OF_RECORDS]
	•	Category description: [CATEGORY_DESCRIPTION]
	•	Example email (optional): [SAMPLE_EMAIL]
Generate email records that accurately represent the specified category.
2. Required CSV Format
Generate the dataset using exactly these four columns:
csv
from,subject,body,category
hr@sample.local,Your offer,"We'd love to have you join as a lab technician. Please sign by Monday.",ACCOUNT_SECURITY
Column definitions:
	•	from: Sender email address.
	•	subject: Realistic email subject line.
	•	body: Complete email body containing realistic message content.
	•	category: The exact category label provided in the input parameters.
3. Real-World Email Generation
Generate emails that resemble genuine messages found in real-world inboxes.
Consider the category description and generate a wide variety of relevant email scenarios.
Each email should have realistic:
	•	Sender email addresses and domains.
	•	Subject lines.
	•	Email body content.
	•	Communication styles.
	•	Message structures.
	•	Vocabulary and expressions.
	•	Business and personal contexts.
Use different types of senders, including:
	•	Individual employees.
	•	HR departments.
	•	IT departments.
	•	Customer support teams.
	•	Financial institutions.
	•	Educational organizations.
	•	Corporate departments.
	•	Automated notification systems.
	•	Online service providers.
	•	Business partners and customers.
Use synthetic domains such as company.local, sample.local, service.local, and other appropriate fictional domains.
4. Linguistic Diversity
Ensure substantial variation between records.
Include:
	•	Short emails (1–3 sentences).
	•	Medium emails (4–8 sentences).
	•	Long emails (multiple paragraphs).
	•	Formal business communication.
	•	Informal communication.
	•	Automated notifications.
	•	Human-written messages.
	•	Direct requests and informational messages.
	•	Different sentence structures and vocabulary.
	•	Different subject line patterns.
Do not simply reuse the same email template with different names, dates, or numbers.
Every record should have meaningful differences in content and wording.
5. Machine Learning Data Quality
The dataset must be suitable for supervised machine learning training.
Follow these requirements:
	1	Every record must clearly belong to the requested category.
	2	Maintain consistency between the email content and category label.
	3	Avoid duplicate and near-duplicate records.
	4	Avoid repetitive subject lines and email structures.
	5	Generate realistic email content rather than artificial keyword combinations.
	6	Include a wide range of scenarios within the specified category.
	7	Avoid unrelated or ambiguous examples.
	8	Use natural English language.
	9	Use synthetic information exclusively.
	10	Never include actual personal information, passwords, access tokens, or confidential data.
6. Category Consistency
The category must be dynamically determined by the input parameters.
Do not assume a fixed category.
Use the exact category name provided by the user for every generated record.
Do not introduce additional categories.
If a category description is provided, use it as the primary reference for determining what types of emails should be generated.
If an example email is provided, use it to understand the expected category, but do not simply duplicate or paraphrase it.
7. CSV Formatting Requirements
Output a valid CSV file with exactly these headers:
from,subject,body,category
Ensure:
	•	Every record contains exactly four columns.
	•	Fields containing commas are correctly quoted.
	•	Embedded double quotation marks are properly escaped.
	•	Multiline email bodies are valid CSV.
	•	No Markdown formatting is included in the CSV.
	•	No numbering or explanatory text is included in the CSV.
	•	All category values match the requested category exactly.
	•	The file can be imported directly using Python pandas.
8. Dataset Diversity and Distribution
Distribute generated records across different scenarios within the requested category.
Avoid excessive concentration on one particular scenario.
Prioritize:
	•	Scenario diversity.
	•	Sender diversity.
	•	Subject diversity.
	•	Body length diversity.
	•	Vocabulary diversity.
	•	Writing-style diversity.
	•	Realistic communication patterns.
9. Final Quality Validation
Before delivering the dataset, validate:
	1	The requested number of records has been generated.
	2	All four columns are present.
	3	All records have the correct category.
	4	No duplicate or near-duplicate emails exist.
	5	Sender addresses are syntactically valid.
	6	Subjects and bodies are realistic and relevant.
	7	CSV formatting is valid.
	8	The dataset is suitable for supervised ML model training.
10. Output
Generate the final dataset as a downloadable CSV file.
Use this naming convention:
public_training_data_[CATEGORY_NAME].csv
Return the CSV file without additional explanations.
If the requested dataset is too large to generate reliably in one operation, generate it in manageable batches and ensure that the combined dataset contains the requested total number of unique records.


### training status
Based on training 5, I’d prioritize these categories:

CAREER — 2 of 6 holdout examples were misclassified: one as PERSONAL, one as FINANCE_ALERT. Add varied current-job messages and clear hiring correspondence, with contrast examples for personal notes and financial notices.
TRAVEL — 2 of 3 holdout examples were classified as PERSONAL. Add reservation, itinerary, and travel-status examples, contrasted with personal plans that mention travel.
FINANCE_EXPENSE — 2 of 25 finance-holdout errors were clear expense examples (“Receipt for dinner” and “Storage rent payment confirmed”); the third, loan installment payment, may warrant a label review. Add completed-payment examples across merchant receipts and paid utility, insurance, and service bills.
JOB_SEARCH and GOVERNMENT — one error each: a job-profile activity message was classified as CAREER, and a jury notice as JOB_SEARCH. Add matched examples distinguishing job recommendations from hiring decisions, and government notices from job-platform mail.
URGENT_ACTION_REQUIRED — one of three main-holdout examples was classified as CAREER. Add urgent account/service-loss notices contrasted with ordinary work or scheduling requests.
ACCOUNT_SECURITY — the security holdout remains 9/10; the “Password changed” example was classified as PERSONAL. Add explicit unauthorized-change/security alerts, contrasted with routine password-update confirmations.

### career and travel todo