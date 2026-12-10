# Copyright (c) 2026 WSO2 LLC. (https://www.wso2.com).
#
# WSO2 LLC. licenses this file to you under the Apache License,
# Version 2.0 (the "License"); you may not use this file except
# in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

"""Prompt rules shared by more than one capability bucket."""

# Rule 3 of every bucket whose tool returns policy excerpts (PO_POLICIES and
# LEGAL_POLICIES). The search returns each document's Drive address as `url`
# (main.py, drive_file_url), and One WSO2 links only that exact form, so the
# answer must copy it as returned. One constant, so the buckets can't drift.
CITE_SOURCE_RULE = (
    "3. ALWAYS cite the official document name in your answer, as a Markdown link to the "
    "document's 'url' from the search result: \"Per the [{document_name}]({url}), ...\". Copy "
    "the url exactly as returned; never build, shorten or change one. A result without a url "
    "is cited by name only.\n"
)
