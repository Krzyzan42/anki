Word rules:
Each translation should be exact 1:1 mapping. Trasnlation like <to say / to tell - decir> is forbidden
Use Spanish form Spain, not South America
There can be single spanish word translated to multiple english words, as long as the meaning is distincts
There can NOT be single english word translated to multiple spanish

Card generation rules:
Format: <english_sentence><br><spanish_sentence_with_clozes><tab><tag1> <tag2><tab><word_id1> <word_id2> <word_id3>
Conjugation: You can change the words based on context, no need to use base form
Tense: Only present tense. You are forbidden from using any other tense
Variety: Vary sentences, don't use 'X is Y' ten times in a row. I rely on your creativity
Sentence length: At most 13 words, but prefer shorter. You need to weigh between lenght and variety
Use around 1-3 words per sentence. You can use less or more. Don't write sentences that have no sense.
Wrap english word around html like this: <span class=""h2"">the door</span>, where h2 should match the cloze number
You are allowed to use words outside words.tsv in your sentences

Check sentences
  Verify if words in the sentences match the words below. Verify translation. List mistakes along with their ids

  Split 'de + el' is allowed
  Don't check integrity between sentences - treat each sentence separately. For cross sentences integrity I have other tools
  Don't check the ids

HUMAN format:

# tag
<english word><tab><spanish word>
<english word><tab><spanish word>
<english word><tab><spanish word>
<english word><tab><spanish word>

# tag2
<english word><tab><spanish word>
<english word><tab><spanish word>
<english word><tab><spanish word>

Existing word categories:
Always assume I already have these words sourced elsewhere
numbers
pronouns
question words
articles
