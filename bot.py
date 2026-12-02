import asyncio
import difflib
import io
import json
import logging
import os
import random
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

try:  # Windows konsolida o'zbekcha harflar to'g'ri chiqishi uchun
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import aiohttp
import numpy as np
import soundfile as sf
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import BotCommand, CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from faster_whisper import WhisperModel

# =====================================================
# SOZLAMALAR: token va kalitlar kodga yozilmaydi.
# Ular Render'ning "Environment" bo'limidan (yoki kompyuterda `set` buyrug'i bilan) olinadi:
#   BOT_TOKEN, MY_ID, GEMINI_API_KEY (ixtiyoriy), MODEL_SIZE (ixtiyoriy)
# =====================================================
TOKEN = os.getenv("BOT_TOKEN") or "BU_YERGA_BOT_TOKEN"
MY_ID = int(os.getenv("MY_ID") or 0)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or ""   # bo'sh bo'lsa, tayyor matnlar ishlatiladi
# =====================================================

# Whisper modeli (faqat inglizcha modellar tezroq va aniqroq):
#   "tiny.en"  - eng tez, aniqligi pastroq
#   "base.en"  - tez va yaxshi (tavsiya)
#   "small.en" - eng aniq, lekin sekinroq
MODEL_SIZE = os.getenv("MODEL_SIZE") or "base.en"
CPU_THREADS = int(os.getenv("CPU_THREADS") or min(os.cpu_count() or 2, 4))

# Gemini model nomlari tez-tez o'zgaradi. Birinchisi ishlamasa keyingisi sinab ko'riladi.
GEMINI_MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]

logging.basicConfig(level=logging.INFO)

if TOKEN == "BU_YERGA_BOT_TOKEN":
    print("XATO: BOT_TOKEN sozlanmagan. Render'da Environment bo'limiga kiriting.")
    sys.exit(1)

BASE = Path(__file__).parent
RESULTS_FILE = BASE / "results.json"
AI_ON = bool(GEMINI_API_KEY)
AI_COOLDOWN_UNTIL = 0.0  # AI limiti tugasa, shu vaqtgacha AI so'ralmaydi (bot sekinlashmaydi)


def ai_available() -> bool:
    return AI_ON and time.time() >= AI_COOLDOWN_UNTIL


def ai_cooldown(minutes: int = 30):
    global AI_COOLDOWN_UNTIL
    AI_COOLDOWN_UNTIL = time.time() + minutes * 60


# ---------- TAYYOR MATNLAR (bot ichida, alohida fayl kerak emas) ----------
BUILTIN_TEXTS = {
    "beginner": [
        ("The Red Bike", "Tom has a red bike. He rides it to school every day. One morning, the bike has a flat tire. Tom is sad, but his father helps him. They fix the tire together in ten minutes. Now Tom is happy again, and he rides to school with a big smile."),
        ("At the Market", "Every Sunday, my mother and I go to the market. We buy fresh bread, red apples, and sweet tomatoes. The man at the fruit shop always smiles at us. He gives me a small orange for free. I love Sundays because the market is full of colors and music."),
        ("A Rainy Day", "Today it is raining, so I stay at home. I make a cup of hot tea and read my favorite book. My sister draws pictures at the table. Outside, the street is empty and quiet. I like rainy days because they feel calm and warm."),
        ("My Small Garden", "I have a small garden behind my house. I grow flowers, mint, and two tomato plants. Every evening, I give them water. Last week, the first tomato became red. I picked it and ate it with bread. It was the best tomato of my life."),
        ("The New Teacher", "Today we have a new English teacher. Her name is Miss Dilya. She is young and very friendly. She tells us funny stories in English, and we all laugh. After the lesson, I understand more words than before. I cannot wait for tomorrow's class."),
        ("My Morning", "I wake up at seven o'clock every morning. I wash my face and brush my teeth. Then I eat bread and drink hot tea. At eight o'clock, I go to school by bus. I like mornings because the streets are quiet and the sun is bright."),
        ("The Blue Bag", "Anna has a new blue bag. She puts her books, a pen, and an apple in it. On the bus, she loses the bag by mistake. A kind boy finds it and runs after the bus. Anna says thank you and gives him the apple."),
        ("A Day at the Beach", "We go to the beach on Friday. The water is warm, and the sand is soft. My brother builds a big sand house. I swim with my cousin for an hour. In the evening, we eat ice cream and watch the sunset."),
        ("My Grandmother", "My grandmother lives in a small village. She has a big garden with apples and grapes. Every summer, I visit her for two weeks. She tells me old stories and cooks delicious soup. I love her very much."),
        ("The Hungry Dog", "There is a hungry dog near my house. He is brown and has a short tail. Every day, I give him some bread and water. Now he waits for me at the gate. When he sees me, he jumps and barks happily."),
        ("Shopping with Dad", "On Saturday, I go shopping with my dad. We buy rice, eggs, milk, and fruit. Dad pays at the shop, and I carry the bags. On the way home, he buys me a small chocolate. It is my favorite part of the day."),
        ("A Cold Winter Day", "It is very cold today, and there is snow outside. I wear my warm coat, hat, and gloves. My friends and I make a big snowman. We give him a red scarf and two black eyes. Then we go home and drink hot chocolate."),
        ("The Library", "I go to the library every Wednesday. It is a quiet place with many books. I take two books and sit near the window. Sometimes I read for three hours. The librarian knows me, and she always says hello."),
        ("My Little Sister", "My little sister is five years old. She loves drawing and singing. Every evening, she shows me her new pictures. Today she drew a house, a tree, and our cat. I put the picture on the wall of my room."),
        ("The Football Match", "Our school has a football match today. I play in the middle, and my friend Bek is the goalkeeper. In the first half, we score one goal. The other team scores two goals after that. We lose, but we are not sad because it was fun."),
        ("A Birthday Cake", "Today is my mother's birthday. My sister and I make a chocolate cake for her. We put sugar, eggs, and flour in a bowl. The cake looks a little strange, but it tastes good. Mom smiles and says it is the best cake ever."),
        ("At the Doctor", "I have a sore throat and a headache, so I go to the doctor. She looks at my throat and asks some questions. Then she tells me to drink warm water and rest. After three days, I feel much better and go back to school."),
        ("The Old Clock", "There is an old clock on our wall. It is bigger than my head and makes a loud sound. My grandfather bought it many years ago. Every hour, it sings a little song. I think it is the oldest member of our family."),
        ("My Favorite Fruit", "My favorite fruit is the watermelon. In summer, my father buys a big one from the market. We cut it into many pieces and eat it in the garden. The juice runs down my hands, and I laugh. Summer tastes like watermelon."),
        ("A Lost Key", "I cannot find my key. I look in my bag, my pockets, and under the table. Then my brother laughs and points to the door. The key is in the lock! I feel a little silly, but I am also happy."),
        ("The Bus Driver", "Mr. Karim is our bus driver. He wears a blue hat and always smiles at us. When it rains, he waits for the late students. He knows the name of every child on the bus. We all like him very much."),
        ("Pizza Night", "On Friday nights, my family makes pizza. Dad prepares the dough, and I put cheese and tomatoes on top. My sister adds olives because she loves them. After twenty minutes, the kitchen smells wonderful. We eat together and talk about our week."),
        ("A New Phone", "My brother has a new phone. It is thin, black, and very fast. He takes many photos of our cat and our garden. Today he shows me a funny video, and we laugh a lot. I want a phone like his one day."),
        ("The Park", "There is a big park near my home. It has green grass, tall trees, and a small lake. On Sundays, many families come here. Children play, and old men play chess. I like to sit on a bench and watch the ducks."),
        ("My Teacher's Advice", "Our teacher says, practice a little every day. So I read ten English words each morning. At first it is hard, but now I remember many of them. Last week, I understood a short song in English. I am proud of myself."),
        ("The Rainbow", "After the rain, I see a rainbow in the sky. It has red, orange, yellow, green, blue, and purple. My little brother runs outside to look at it. He asks me where the rainbow ends. I do not know, but we smile and look together."),
        ("A Walk with Grandpa", "Every evening, I walk with my grandfather. He walks slowly, but he knows every tree on our street. He tells me which flowers bloom in spring. When we come home, my grandmother has hot tea ready. These walks are my favorite time."),
        ("The Fish Market", "Early in the morning, we go to the fish market. The fishermen shout the prices loudly. Dad chooses two big fish and pays. The seller puts them in a bag with some ice. At home, mom cooks them with lemon and potatoes."),
        ("My Best Subject", "My best subject is math. I like numbers because they are clear and logical. Every day, our teacher gives us a small puzzle. Yesterday, I solved it before everyone else. My friends say I am a little math machine."),
        ("A Train Trip", "Today I travel by train to see my aunt. I sit near the window and watch the fields go by. A girl next to me shares her cookies. We talk about school and music. When the train stops, I am sorry to say goodbye."),
        ("The Neighbor's Cat", "Our neighbor has a white cat called Snow. She likes to sleep on our wall in the sun. Sometimes she visits our kitchen and asks for milk. My mother pretends to be angry, but she always gives her a little. Snow is a clever cat."),
        ("A Quiet Evening", "Tonight, the whole family stays at home. Dad reads the news, and mom knits a scarf. My sister does her homework, and I listen to music. Nobody talks much, but the room feels warm. I love quiet evenings like this."),
        ("The School Bell", "The school bell rings at nine o'clock. All the students run into the classrooms. Our teacher says good morning and opens the window. Today we write a short story about our summer. I write about my trip to the mountains."),
        ("A Gift for Dad", "Dad's birthday is tomorrow, and I want to give him a gift. I have only ten dollars, so I buy him a cup and some tea. I wrap it in blue paper and write a small note. Dad opens it and hugs me tightly. I am the happiest child."),
        ("The Bakery on the Corner", "There is a small bakery on our corner. Every morning, it smells of fresh bread. The baker gives me a warm piece when I pass. I eat it on the way to school. It is the best breakfast in the world."),
    ],
    "intermediate": [
        ("The Lost Umbrella", "Last week I left my umbrella on a bus, and of course it started raining that afternoon. I walked home completely soaked. To my surprise, the driver found the umbrella and returned it to me the next day. It reminded me that people can be much kinder than we expect."),
        ("A Different Morning", "Instead of checking my phone, I decided to take a walk before work. The streets were quiet, and the air smelled of fresh bread. I realised that I had not noticed my own neighbourhood for months. Since then, I have walked every morning."),
        ("The Night Train", "Last summer I took a night train to visit my cousin in another city. At first I could not sleep because the carriage was noisy and the bed was narrow. Then I opened the curtain and saw the moon above the empty fields. A woman in the next seat shared her tea and told me stories about her village. By morning, I had a new friend and a very good memory."),
        ("The Broken Phone", "My phone broke on Monday, and I thought my week would be a disaster. Without it, I could not check messages, take photos, or even find my way to the bus stop. By Wednesday, however, I noticed something strange. I was reading more, talking to people on the bus, and sleeping better. When the repair shop called, I was almost sorry to get the phone back."),
        ("Learning to Cook", "I never cooked anything until last year, when I moved to a new city and lived alone. My first dinner was burnt rice and a very salty egg. Instead of giving up, I watched videos, wrote down simple recipes, and practiced every evening. Now I can make soup, pasta, and even plov that my friends actually ask for. Cooking taught me that patience matters more than talent."),
        ("The Old Bookshop", "Near my university there is a tiny bookshop that smells of dust and coffee. The owner, an elderly man with round glasses, remembers every book he has ever sold. Once I asked him for something easy to read in English, and he gave me a thin novel with a torn cover. I finished it in two days. Since then, I visit him every week, and he always has a new surprise for me."),
        ("The Marathon", "Last spring I decided to run my first marathon, even though I had never run more than five kilometres. For months, I trained before sunrise, and my legs ached almost every day. On the day of the race, I was so nervous that I could not eat breakfast. Surprisingly, the crowd's cheering carried me through the last difficult kilometres. I finished slowly, but I have never felt prouder."),
        ("A Job Interview", "I arrived at the interview twenty minutes early, but my hands were still shaking. The manager asked me why I wanted the job, and for a moment my mind went completely blank. Then I remembered to speak honestly about what I enjoy. We ended up talking for an hour, and she laughed at my jokes. Two days later, they called to offer me the position."),
        ("The Street Musician", "Every evening, a street musician plays the violin near the metro station. Most people hurry past without looking at him, but I always stop for a minute. One rainy night, he played a slow, sad melody that made the whole crowd go quiet. When it ended, strangers smiled at each other. I realised that music can turn a busy street into a shared moment."),
        ("Moving Abroad", "When my cousin moved abroad for university, she was afraid she would feel lonely. The first weeks were difficult because she missed her family and struggled with the language. However, she joined a cooking club and met people from many countries. Now she cooks Uzbek dishes for her friends every Sunday. She says that leaving home taught her how much she loves it."),
        ("The Power Cut", "Last winter, the electricity went out in our whole neighbourhood during a snowstorm. At first, we complained because we could not charge our phones or watch television. Then we lit candles, made tea on the gas stove, and played board games. We talked more that night than we had in months. When the lights came back, I almost wished they hadn't."),
        ("A Garden on the Balcony", "I live in a small flat, so I thought I could never have a garden. Then a friend gave me a few pots, and I started growing herbs on my balcony. At first, most of the plants died because I watered them too much. Little by little, I learned what each one needed. Now my kitchen always smells of fresh mint and basil."),
        ("The Wrong Train", "I was in a hurry and jumped onto the first train I saw. Ten minutes later, I realised it was going in the opposite direction. I got off at a tiny station with no shops and no taxis. A friendly old man showed me a path to the next village, where I caught the right train. I was three hours late, but I had a good story to tell."),
        ("Learning the Guitar", "Three months ago, I bought a cheap guitar and promised myself to practise every day. My fingers hurt, and the first songs sounded terrible. My neighbour even knocked on the wall once. But I kept going, and last week I played a complete song for my family. They clapped louder than the song deserved, and I could not stop smiling."),
        ("A Letter from a Friend", "Yesterday I found a real letter in my mailbox, which hardly ever happens now. It was from an old school friend who lives in another country. She described her new job, her small apartment, and the strange food she was trying. I read it three times and then wrote a long answer by hand. Somehow, it felt more personal than any message."),
        ("The Rainy Festival", "The village festival was supposed to be outdoors, but it started pouring just before noon. Instead of cancelling, everyone moved the tables into the school hall. Grandmothers brought homemade pies, and the band played on the stage between the desks. It was crowded and loud, and nobody wanted to leave. People still say it was the best festival we have ever had."),
        ("My First Day at Work", "On my first day at work, I got lost in the building and walked into the wrong meeting. Everyone looked at me, and I wanted to disappear. Fortunately, a colleague smiled and showed me the correct room. By lunchtime, we were laughing about it together. I learned that most people remember kindness far longer than mistakes."),
        ("The Mountain Hike", "We started the hike early, when the air was still cold and the path was covered in mist. After three hours, my legs felt like stones, and I wanted to turn back. My friend encouraged me to take just one more step, again and again. When we finally reached the top, the clouds opened, and the whole valley appeared below us. The effort suddenly seemed small."),
        ("A Difficult Decision", "For weeks, I could not decide whether to accept a job in another city. The salary was higher, but I would have to leave my friends and my family. I made lists, asked for advice, and still felt confused. Finally, I realised that I was more excited by the new challenge than afraid of it. I packed my bags the next month."),
        ("The Lost Wallet", "While I was walking home, I noticed a wallet lying on the pavement. Inside, there was some money, a bank card, and a photograph of a smiling child. I took it to the police station, even though I was tired. The next morning, the owner called to thank me with tears in her voice. Doing the right thing made my whole week brighter."),
        ("Cooking for Guests", "I invited my friends for dinner and decided to prepare everything myself. The soup was too salty, the meat was slightly burnt, and the dessert never rose properly. To my surprise, my friends ate everything and asked for more. They said the food tasted like it was made with care. After that evening, I stopped worrying about being perfect."),
        ("An Unexpected Visitor", "One afternoon, a small bird flew through our open window and landed on the kitchen table. We were afraid to move in case we scared it away. It looked around, ate a few crumbs, and then stared at us as if we were the guests. After about ten minutes, it flew back outside. My little brother talked about it for weeks."),
        ("The Bookshop Cafe", "Next to my office there is a cafe that is also a bookshop. You can take any book from the shelves and read it while you drink your coffee. I often go there at lunch and read a few chapters. Sometimes I forget the time completely and return to work late. My manager has stopped asking where I have been."),
        ("Learning to Swim", "I was twenty-five when I finally learned to swim. For years, I had been embarrassed to admit that I was afraid of deep water. My instructor was patient and never made me feel stupid. After several weeks of practice, I crossed the pool without touching the bottom. Now I swim every Saturday and wonder why I waited so long."),
        ("A Quiet Village", "My grandparents live in a village where nothing seems to change. The days begin with the sound of roosters and end with the smell of wood smoke. There is no fast internet, so my cousins and I spend our time outside. We swim in the river, pick fruit, and listen to old stories. When I return to the city, the silence stays with me."),
        ("The Language Exchange", "I joined a language exchange group to practise my English. Each week, I speak English with a Canadian student, and then we speak Uzbek for the same amount of time. His pronunciation of my language is hilarious, and he laughs at my English mistakes too. We have become good friends. I have learned that practising with a friend is much less stressful."),
        ("A Sleepless Night", "Last night I could not sleep, so I sat by the window and watched the city. A few lights were still on, and a lonely taxi drove down the empty road. I thought about my plans, my worries, and the things I had forgotten to do. Strangely, I felt calmer when the sun finally rose. Some problems seem smaller in the morning."),
        ("The Photograph", "While cleaning the attic, I found an old photograph of my parents when they were young. They were standing in front of a car, laughing at something outside the picture. I had never seen them look so carefree. I showed it to my mother, and she told me the story behind it for an hour. That small piece of paper brought back a whole summer."),
        ("A Bad Haircut", "I wanted a small change, but the hairdresser cut far more than I expected. When I looked in the mirror, I almost cried. For a week, I wore a hat everywhere, even indoors. Eventually, my friends said that the new style actually suited me. Now I find it funny that I worried so much about a few centimetres of hair."),
        ("The Volunteer Day", "Last Saturday, I joined a group of volunteers who were cleaning a local park. We collected bottles, bags, and old papers for four hours. I was tired and dirty by the end, but I felt good. Children passing by thanked us and promised to keep the park clean. It is surprising how much difference a small group can make."),
        ("A New Neighbour", "A new family moved into the flat next to ours last month. At first, we only exchanged polite greetings in the corridor. Then my mother baked a cake and invited them for tea. Now the children play together in the yard, and we borrow sugar from each other like old friends. A simple cake changed the whole atmosphere of our floor."),
        ("The Missed Flight", "I arrived at the airport thirty minutes late and watched my plane leave through the window. I was furious with myself and with the traffic. The airline offered me another flight the next day, so I had to spend a night in the city. I wandered through the old streets, tried local food, and met friendly people. In the end, the mistake became the best part of the trip."),
        ("Winter Evenings", "In winter, our family spends the evenings in one room around the heater. Grandfather tells stories about his youth, and we pretend to know them already. Mother brings tea and dried fruits, and the windows slowly fog up. Outside, snow covers everything in silence. I think this is the warmest feeling in the world."),
        ("The Chess Club", "I joined the school chess club because I thought it would be easy. In my first game, I lost in less than ten minutes. The coach explained my mistakes calmly and showed me a few simple ideas. Since then, I have improved a little each week. Chess has taught me to think before I move, which is useful in life too."),
        ("A Day Without Internet", "One day my internet stopped working, and the company said it would take until evening to fix it. I felt anxious at first, as if I were disconnected from the world. Then I tidied my desk, called my grandmother, and finished a book I had abandoned months ago. By evening, I was strangely disappointed when the connection returned."),
        ("The Last Bus Home", "I missed the last bus after a long evening with friends, so I decided to walk home. The streets were empty, and my footsteps echoed between the buildings. Halfway, I passed a bakery where the lights were already on. The baker gave me a warm roll for free and wished me a safe journey. I arrived late, but I felt oddly happy."),
    ],
    "advanced": [
        ("The Habit of Curiosity", "Curiosity is rarely rewarded in the short term, which is precisely why so few people cultivate it. Those who persistently ask questions, however, tend to accumulate a depth of understanding that cannot be acquired through memorisation alone. Over the years, that quiet advantage compounds in remarkable ways."),
        ("The Value of Boredom", "In an age of constant notifications, boredom has become almost extinct, and that may be a loss. When the mind is left without stimulation, it begins to wander, connect distant ideas, and invent things that no deadline could produce. Many writers and scientists have described their best insights arriving in the shower or during a long walk, not at their desks. Perhaps the habit of filling every empty moment with a screen quietly deprives us of the very space in which originality grows."),
        ("Cities That Never Sleep", "Some cities are celebrated for never sleeping, yet the people who keep them awake rarely get the credit they deserve. Bakers begin kneading dough long before dawn, nurses walk through silent corridors, and drivers carry strangers home through empty avenues. Their work is largely invisible precisely because it succeeds: when everything functions smoothly, nobody notices the effort behind it. A city's character, one might argue, is measured less by its landmarks than by the quiet labour that sustains them."),
        ("The Language of Maps", "A map is never a neutral picture of the world; it is an argument about what matters. By deciding which roads to highlight, which borders to draw, and which places to leave blank, the mapmaker quietly shapes how we imagine distance and importance. Medieval travellers trusted charts filled with sea monsters, while modern commuters trust glowing screens that sometimes lead them into rivers. In both cases, the lesson is the same: it is wise to admire a map, but wiser still to ask who drew it."),
        ("Why We Forget", "Forgetting is usually treated as a flaw, yet cognitive scientists increasingly regard it as a feature of a healthy mind. If we remembered every conversation, every face, and every trivial detail, we would struggle to separate what is important from what is merely vivid. By letting go of the irrelevant, the brain makes room for patterns and principles that can actually guide decisions. In that sense, memory is less like a recording device and more like a careful editor, deciding what deserves to stay."),
        ("The Economics of Attention", "In the modern economy, attention has become a scarce resource, and companies compete fiercely to capture it. Every notification, headline, and autoplay video is designed to hold our gaze for a few more seconds. The consequence is not merely distraction but a gradual erosion of our ability to focus on anything demanding. Those who learn to protect their attention may find themselves with a considerable advantage, since deep thinking increasingly resembles a rare skill rather than a common habit."),
        ("On Learning from Failure", "We often celebrate success while hiding the failures that made it possible. Yet most significant achievements are built upon a long sequence of unsuccessful attempts, each of which teaches something that comfort never could. The difficulty lies not in failing but in interpreting failure honestly, without excuses or self-pity. People who treat mistakes as information, rather than as verdicts on their worth, tend to improve faster and take bolder risks."),
        ("The Quiet Influence of Libraries", "Libraries rarely make headlines, yet they quietly shape the intellectual life of entire communities. They offer free access to knowledge, a calm space to think, and a gentle reminder that curiosity should not depend on income. In an age of endless information, their role is perhaps more important than ever, because they help people distinguish reliable sources from noise. A society that neglects its libraries risks neglecting the very habits that sustain a thoughtful public."),
        ("Cities and Silence", "Silence has become a luxury in modern cities, where traffic, construction, and conversation blend into a constant hum. Researchers have linked prolonged exposure to noise with stress, poor sleep, and reduced concentration. Consequently, some urban planners now treat quiet green spaces as essential infrastructure rather than decoration. A small park may not appear impressive on a budget sheet, but its contribution to public wellbeing is difficult to measure and even harder to replace."),
        ("The Ethics of Convenience", "Convenience is seductive because it removes friction from daily life, yet it often hides costs that we prefer not to examine. Cheap clothing, instant delivery, and disposable packaging all depend on labour and resources that remain largely out of sight. Recognising this does not require abandoning modern comforts, but it does invite a more thoughtful relationship with what we buy. Perhaps the most radical act is simply to ask where things come from."),
        ("Why Languages Die", "Roughly every few weeks, a language somewhere in the world falls silent as its last fluent speaker passes away. The causes are rarely dramatic; more often, younger generations drift toward dominant languages that promise education and employment. What disappears with them is not only vocabulary but also a distinctive way of describing the world, including stories, humour, and ecological knowledge. Preserving a language, therefore, is less about nostalgia than about protecting a unique form of human understanding."),
        ("The Myth of Multitasking", "Despite its popularity as a boast, multitasking is largely an illusion. The brain does not perform several demanding tasks simultaneously; instead, it switches rapidly between them, losing time and accuracy with each transition. People who believe they excel at multitasking frequently perform worse than those who concentrate on one thing at a time. The practical lesson is uncomfortable but simple: finishing one task properly is usually faster than juggling five unfinished ones."),
        ("Walking as a Way of Thinking", "Philosophers and writers have long praised walking as a stimulus to thought. Without the pressure of a desk or a screen, the mind relaxes, and ideas that resisted effort suddenly appear. Modern studies support this impression, suggesting that moderate exercise enhances creativity and problem solving. It is a rare example of an ancient habit that science has not so much replaced as confirmed, and it costs nothing but time."),
        ("The Value of Disagreement", "A community in which everyone agrees may feel harmonious, but it is rarely wise. Disagreement exposes weak arguments, forces people to clarify their assumptions, and prevents comfortable errors from hardening into policy. The challenge is to disagree without contempt, treating an opponent as a partner in the search for truth rather than as an enemy. Societies that master this skill tend to correct their mistakes faster than those that silence their critics."),
        ("The Hidden Cost of Perfectionism", "Perfectionism is often mistaken for high standards, but the two are not identical. A person with high standards is motivated by improvement, whereas a perfectionist is paralysed by the fear of falling short. As a result, projects are delayed, feedback is avoided, and genuine creativity is smothered by self-criticism. Learning to release work that is good, rather than flawless, can be surprisingly liberating and, ironically, often leads to better results."),
        ("Rivers and Civilisations", "Great civilisations have almost always grown beside rivers, which provided water, fertile soil, and convenient routes for trade. The regular flooding of the Nile, for instance, allowed ancient Egyptians to plan their agriculture with remarkable confidence. Yet rivers also demanded cooperation, because irrigation and flood control required organised communities. In this sense, geography did not merely offer opportunities; it encouraged the social institutions that made large societies possible."),
        ("The Psychology of Habits", "Most of our daily behaviour is governed not by deliberate decisions but by habits formed through repetition. A cue triggers a routine, and the routine brings a reward, which strengthens the cycle. Understanding this loop is helpful because it suggests that willpower alone is rarely the best strategy for change. It is usually more effective to redesign the environment so that good habits become the easiest option and unhelpful ones require effort."),
        ("Time and Patience", "Our culture admires speed, yet many of the most valuable things develop slowly. Trust between people, mastery of a craft, and a deep understanding of a subject cannot be hurried without damaging their quality. Impatience tempts us to abandon projects just before the results become visible. Those who endure the dull middle stretch, when progress seems invisible, often discover that patience was the most decisive talent all along."),
        ("Public Transport and Community", "A good public transport system does more than move people from one place to another. It places strangers in the same space, reduces the dependence on private cars, and gives people without much money access to education and work. Cities that invest in reliable buses and trains tend to be cleaner, quieter, and more equal. The benefits are rarely dramatic on any given day, but over decades they transform the character of a city."),
        ("The Art of Listening", "Listening is often treated as a passive activity, yet genuine listening demands effort and humility. It requires setting aside our own opinions long enough to understand what another person actually means. Many conflicts are prolonged not by deep disagreement but by the assumption that we have already understood each other. A person who listens carefully rarely needs to speak much, and when they do, their words usually carry unexpected weight."),
        ("Sleep as a Foundation", "Sleep is frequently sacrificed in the name of productivity, which is a costly mistake. During sleep, the brain consolidates memories, clears waste products, and restores emotional balance. Chronic sleep deprivation, by contrast, impairs judgement, weakens immunity, and increases the risk of serious illness. It is therefore misleading to regard rest as the opposite of work; in reality, it is one of the conditions that make good work possible."),
        ("Translation and Meaning", "Translators know that words rarely correspond neatly from one language to another. A single term may carry a cultural history, a tone of voice, or a pun that vanishes in transfer. The translator must therefore decide what to preserve and what to sacrifice, and no choice is entirely innocent. Perhaps this is why translation, at its best, feels less like copying and more like a patient conversation between two ways of seeing the world."),
        ("The Lessons of Old Buildings", "Old buildings often seem inefficient by modern standards, but many of them have survived for centuries for good reasons. Thick walls kept interiors cool in summer and warm in winter, while local materials reduced the need for transport. Contemporary architects increasingly study these traditional techniques in search of sustainable solutions. The past, it turns out, is not merely a source of nostalgia but a practical archive of ideas that were tested by time."),
        ("Generosity and Happiness", "Surprisingly, spending money on others tends to increase happiness more reliably than spending it on ourselves. Researchers have observed this effect across different countries and income levels, which suggests that it is not merely a cultural accident. Generosity appears to strengthen social bonds and provide a sense of purpose that possessions cannot supply. The implication is not that sacrifice is always virtuous, but that connection is among the most dependable sources of satisfaction."),
        ("The Problem with Rankings", "Rankings promise clarity in a complicated world, offering a single number to summarise the quality of universities, cities, or products. However, this apparent precision often disguises arbitrary choices about what to measure and how to weigh it. Once a ranking becomes important, institutions begin to optimise for the metric rather than for genuine quality. Wise readers treat such lists as a starting point for questions, not as final answers."),
        ("Memory and Storytelling", "Human beings remember stories far more effectively than lists of facts. A narrative provides context, emotion, and a sequence that the mind can follow naturally. This is why ancient cultures preserved their laws, histories, and values in tales rather than in tables. Teachers and speakers who understand this principle can make even complex ideas memorable, simply by placing them within a human situation that the audience can imagine."),
        ("The Silent Work of Bees", "Bees are responsible for pollinating a large share of the crops that feed humanity, yet their contribution is largely invisible to ordinary consumers. In recent years, populations have declined because of pesticides, habitat loss, and disease. The consequences extend far beyond honey, threatening fruits, vegetables, and the stability of entire ecosystems. Protecting these small insects is therefore not a sentimental gesture but a practical necessity for food security."),
        ("Learning in Adulthood", "Many adults assume that learning becomes difficult after a certain age, but research paints a more encouraging picture. While some processes slow down, adults bring experience, discipline, and clear motivation that younger students often lack. Learning a language, an instrument, or a profession later in life may demand more patience, yet it can also bring a deeper appreciation of the process. The real obstacle is often fear of looking foolish, not any biological limit."),
        ("The Weight of Words", "Words can wound or heal, and their effect often outlasts the moment in which they were spoken. A careless remark may be forgotten by the speaker yet remembered for decades by the listener. Conversely, a sincere word of encouragement can change the direction of a young person's life. Because we rarely know which of our sentences will matter, it is prudent to speak as though each one might."),
        ("Cooking as Culture", "Food is never merely fuel; it carries memory, identity, and a sense of belonging. A dish prepared according to a family recipe connects the cook to generations of ancestors who made it before. Migrants frequently preserve their culture through cooking long after they have abandoned other traditions. This explains why sharing a meal remains one of the most effective ways to build trust between people who otherwise have little in common."),
        ("The Limits of Technology", "Technology solves many problems, but it also creates the impression that every difficulty has a technical solution. Loneliness, injustice, and a lack of meaning, however, cannot be fixed by a clever application alone. Treating human problems as engineering puzzles risks ignoring the values and relationships that give them significance. The most useful tools are those that support human judgement rather than attempt to replace it."),
        ("Mountains and Perspective", "Spending time in the mountains has a peculiar effect on the mind. Problems that seemed enormous in the city shrink when set against ancient rock and endless sky. This is not escapism but a recalibration of scale, which allows us to see our worries more accurately. Many people return from such journeys not with solutions but with a calmer attitude, which is sometimes the more valuable gift."),
        ("The Craft of Writing", "Good writing rarely emerges in a single burst of inspiration. It is typically the result of drafting, cutting, and rearranging until every sentence earns its place. Beginners are often discouraged by their first drafts, not realising that experienced authors also produce clumsy ones. The difference lies in persistence: professionals trust the process of revision, knowing that clarity is usually discovered rather than achieved immediately."),
        ("Trust in Strangers", "Modern life depends on a remarkable degree of trust in strangers. We eat food prepared by people we will never meet, drive on roads built by unknown workers, and rely on information provided by distant experts. When this trust works, it is almost invisible; when it fails, the consequences are immediate and severe. Maintaining honesty in small, anonymous interactions is therefore one of the quiet foundations of a functioning society."),
        ("The Meaning of Home", "Home is not simply a building but a feeling of being understood without explanation. People who have lived abroad often discover that home is less a place than a collection of small habits, smells, and voices. A familiar tea, a particular phrase, or the sound of a particular language can restore that feeling instantly. This may explain why homesickness, though uncomfortable, is also a quiet proof that we have loved something deeply."),
    ],
}

TEXTS: dict[str, list] = {
    lvl: [{"title": t, "text": x} for t, x in items] for lvl, items in BUILTIN_TEXTS.items()
}
_seen = {lvl: {i["title"] for i in items} for lvl, items in TEXTS.items()}
# Ixtiyoriy: texts*.json fayllari bo'lsa, ulardagi yangi matnlar ham qo'shiladi
for _f in sorted(BASE.glob("texts*.json")):
    try:
        for _lvl, _items in json.loads(_f.read_text(encoding="utf-8")).items():
            for _it in _items:
                if _it["title"] not in _seen.setdefault(_lvl, set()):
                    TEXTS.setdefault(_lvl, []).append({"title": _it["title"], "text": _it["text"]})
                    _seen[_lvl].add(_it["title"])
    except Exception as _e:
        print(f"Ogohlantirish: {_f.name} o'qilmadi ({_e}). Bu fayl o'tkazib yuborildi.")
print(f"Matnlar soni: {sum(len(v) for v in TEXTS.values())}")

router = Router()  # bot hamma foydalanuvchi uchun ochiq

CURRENT: dict[int, dict] = {}                # joriy matn: {"text", "title", "level"}
PREFETCH: dict[str, asyncio.Task] = {}       # oldindan tayyorlab qo'yilgan AI matnlar
SESSION: aiohttp.ClientSession | None = None  # bitta umumiy ulanish (tezroq)
whisper: WhisperModel | None = None
whisper_error: str | None = None
whisper_ready = asyncio.Event()

LEVEL_INFO = {
    "beginner": ("A1-A2 (simple words, short sentences, present and past simple)", "40-60"),
    "intermediate": ("B1-B2 (everyday vocabulary, some complex sentences)", "70-100"),
    "advanced": ("C1 (rich vocabulary, complex structures)", "100-130"),
}
TOPICS = [
    "an unusual animal", "a small adventure", "a funny misunderstanding", "space and stars",
    "a famous invention", "a day in a big city", "food from around the world", "a surprising fact about the ocean",
    "a mysterious old house", "friendship", "a sports moment", "a journey by train",
    "technology in daily life", "a strange dream", "a kind stranger", "a mountain trip",
]

HELP_TEXT = (
    "ℹ️ Bot haqida\n\n"
    "Men ingliz tilida ovoz chiqarib o'qishni mashq qilishingizga yordam beraman.\n\n"
    "Nimalar qila olaman:\n"
    "📖 Daraja bo'yicha matn beraman (Beginner, Intermediate, Advanced). Matnlar AI yozadi, "
    "AI ishlamasa tayyor matnlar beriladi.\n"
    "🎙 Siz matnni o'qib, voice message yuborasiz.\n"
    "🔍 Ovozingizni matnga aylantirib, asl matn bilan solishtiraman va aytaman:\n"
    "   • necha foiz so'z to'g'ri o'qilgani\n"
    "   • qaysi so'zlar xato yoki noaniq aytilgani\n"
    "   • qaysi so'zlar tushib qolgani\n"
    "   • men aynan nimani eshitganim\n"
    "📖 Xato o'qilgan har bir so'zni o'qilishi (transkripsiya), urg'u va tushuntirishi bilan yozib beraman. "
    "Bu AI limiti tugaganda ham ishlaydi.\n"
    "🏆 Natijalaringizni saqlab, reyting jadvalini ko'rsataman: eng yaxshi natijalar, "
    "o'rtacha ball, ketma-ket mashq kunlari.\n\n"
    "Qanday foydalaniladi:\n"
    "1. /start bosing va daraja tanlang\n"
    "2. Matnni ovoz chiqarib o'qing va voice yuboring\n"
    "3. Tahlilni ko'ring, xatolarni takrorlab, qayta urinib ko'ring\n\n"
    "Maslahatlar:\n"
    "• Tinch joyda, aniq va o'rtacha tezlikda o'qing\n"
    "• Matnni boshidan oxirigacha to'liq o'qing\n"
    "• Telefonni og'izga yaqinroq tuting\n\n"
    "Eslatma: tahlil taxminiy. Ba'zan bot noto'g'ri eshitishi mumkin, shuning uchun "
    "foizni mutlaq baho emas, yo'nalish sifatida ko'ring.\n\n"
    "Buyruqlar: /start, /rating, /help"
)


# ---------- NATIJALAR VA REYTING (har bir foydalanuvchi uchun) ----------
def load_results() -> list:
    try:
        data = json.loads(RESULTS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []
    for r in data:  # eski natijalar (faqat egasiniki) uchun
        r.setdefault("uid", MY_ID)
        r.setdefault("name", "Egasi")
    return data


RESULTS: list = load_results()


def save_results():
    del RESULTS[:-5000]  # faqat oxirgi 5000 ta natija saqlanadi
    try:
        RESULTS_FILE.write_text(json.dumps(RESULTS, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        logging.exception("Natijalarni saqlab bo'lmadi")


def user_results(uid: int) -> list:
    return [r for r in RESULTS if r["uid"] == uid]


def streak_days(uid: int) -> int:
    days = {datetime.fromtimestamp(r["ts"]).date() for r in user_results(uid)}
    d = date.today()
    if d not in days:
        d -= timedelta(days=1)  # bugun hali mashq qilmagan bo'lsa, kechagidan sanaymiz
    n = 0
    while d in days:
        n += 1
        d -= timedelta(days=1)
    return n


def short(title: str, n: int = 24) -> str:
    return title if len(title) <= n else title[: n - 1] + "…"


def leaderboard() -> list:
    """Foydalanuvchilar reytingi: oxirgi 10 urinish o'rtachasi (kamida 3 ta urinish bo'lsa)."""
    by_user: dict = {}
    for r in RESULTS:
        by_user.setdefault(r["uid"], []).append(r)
    rows = []
    for uid, rs in by_user.items():
        if len(rs) < 3:
            continue
        rs = sorted(rs, key=lambda x: x["ts"])
        last = [x["acc"] for x in rs[-10:]]
        rows.append((sum(last) / len(last), len(rs), uid, rs[-1].get("name") or "Noma'lum"))
    rows.sort(key=lambda x: (-x[0], -x[1]))
    return rows


def rating_text(uid: int) -> str:
    medals = ["🥇", "🥈", "🥉"]
    lines = ["🏆 Umumiy reyting (oxirgi 10 urinish o'rtachasi)", ""]
    board = leaderboard()
    if board:
        for i, (avg, n, u, name) in enumerate(board[:10]):
            mark = medals[i] if i < 3 else f"{i + 1}."
            you = "  ← siz" if u == uid else ""
            lines.append(f"{mark} {short(name, 18)} · {round(avg)}% · {n} ta{you}")
        pos = next((i + 1 for i, row in enumerate(board) if row[2] == uid), None)
        if pos and pos > 10:
            lines.append(f"Sizning o'rningiz: {pos}")
    else:
        lines.append("Hali reytingga hech kim kirmagan (kamida 3 ta urinish kerak).")

    mine = user_results(uid)
    lines += ["", "👤 Sizning natijalaringiz"]
    if not mine:
        lines.append("Hali natija yo'q. Avval bitta matnni o'qib ko'ring: /start")
        return "\n".join(lines)
    accs = [r["acc"] for r in mine]
    lines += [
        f"• Jami urinishlar: {len(mine)}",
        f"• O'rtacha natija: {round(sum(accs) / len(accs))}%",
        f"• Eng yaxshi natija: {max(accs)}%",
        f"• Ketma-ket kunlar: {streak_days(uid)} 🔥",
    ]
    lines += ["", "🕒 Oxirgi natijalar"]
    for r in reversed(mine[-5:]):
        d = datetime.fromtimestamp(r["ts"]).strftime("%d.%m %H:%M")
        lines.append(f"• {r['acc']}% · {short(r['title'])} · {d}")
    return "\n".join(lines)


# ---------- WHISPER (fonda yuklanadi, bot darrov ishlaydi) ----------
def _load_whisper() -> WhisperModel:
    return WhisperModel(MODEL_SIZE, device="cpu", compute_type="int8", cpu_threads=CPU_THREADS)


async def load_whisper():
    global whisper, whisper_error
    print(f"Whisper modeli ({MODEL_SIZE}) yuklanmoqda... (bot shu paytda ham ishlaydi)")
    try:
        whisper = await asyncio.to_thread(_load_whisper)
        print("Whisper tayyor.")
    except Exception as e:
        whisper_error = str(e)
        print(f"XATO: Whisper modeli yuklanmadi: {e}")
    finally:
        whisper_ready.set()


# ---------- MATN OLISH (Gemini, bepul tarif) ----------
async def generate_ai_text(level: str) -> dict:
    desc, length = LEVEL_INFO.get(level, LEVEL_INFO["intermediate"])
    topic = random.choice(TOPICS)
    prompt = (
        f"Write an interesting short reading text for an English learner at level {desc}. "
        f"Topic: {topic}. Length: {length} words, one paragraph, natural and engaging. "
        "Do not use double quotation marks inside the text. "
        'Reply ONLY with JSON in this exact form: {"title": "...", "text": "..."}'
    )
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 1.0, "maxOutputTokens": 2048},
    }
    headers = {"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"}
    for model in GEMINI_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        async with SESSION.post(url, headers=headers, json=body) as r:
            if r.status != 200:
                err = await r.text()
                print(f"Gemini xato ({model}) {r.status}: {err[:300]}")
                if r.status == 429:
                    ai_cooldown()
                    raise RuntimeError("Bepul limit tugadi")
                continue  # boshqa modelni sinab ko'ramiz
            data = await r.json()
        parts = data["candidates"][0]["content"]["parts"]
        raw = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        start, end = raw.find("{"), raw.rfind("}")
        item = json.loads(raw[start:end + 1])
        return {"title": item["title"].strip(), "text": item["text"].strip()}
    raise RuntimeError("Hech bir Gemini modeli ishlamadi")


async def safe_generate(level: str):
    try:
        return await generate_ai_text(level)
    except Exception as e:
        logging.warning("AI matn olinmadi (%s)", e)
        return None


async def get_text(level: str) -> tuple[dict, str]:
    """Oldindan tayyorlangan AI matn bo'lsa darrov beradi. Limit tugasa tayyor matnlarga o'tadi."""
    if ai_available():
        task = PREFETCH.pop(level, None)
        item = await task if task else await safe_generate(level)
        if item:
            if ai_available():
                PREFETCH[level] = asyncio.create_task(safe_generate(level))
            return item, "🤖 AI matn"
        return random.choice(TEXTS[level]), "📚 Tayyor matn (AI hozir ishlamadi)"
    return random.choice(TEXTS[level]), "📚 Tayyor matn"


# ---------- MENYU ----------
def levels_keyboard():
    b = InlineKeyboardBuilder()
    for level in TEXTS:
        b.button(text=f"📖 {level.capitalize()}", callback_data=f"lvl:{level}")
    b.button(text="ℹ️ Bot haqida", callback_data="help")
    b.button(text="🏆 Reyting", callback_data="rating")
    b.adjust(*([1] * len(TEXTS)), 2)
    return b.as_markup()


@router.message(CommandStart())
async def start(m: Message):
    await m.answer("🎙 Reading mashqi\nDarajani tanlang:", reply_markup=levels_keyboard())


@router.message(Command("help"))
async def cmd_help(m: Message):
    await m.answer(HELP_TEXT, reply_markup=levels_keyboard())


@router.message(Command("rating"))
async def cmd_rating(m: Message):
    await m.answer(rating_text(m.from_user.id), reply_markup=levels_keyboard())


@router.callback_query(F.data == "help")
async def cb_help(cb: CallbackQuery):
    await cb.answer()
    await cb.message.answer(HELP_TEXT, reply_markup=levels_keyboard())


@router.callback_query(F.data == "rating")
async def cb_rating(cb: CallbackQuery):
    await cb.answer()
    await cb.message.answer(rating_text(cb.from_user.id), reply_markup=levels_keyboard())


@router.callback_query(F.data == "levels")
async def back_to_levels(cb: CallbackQuery):
    await cb.answer()
    await cb.message.answer("Darajani tanlang:", reply_markup=levels_keyboard())


@router.callback_query(F.data.startswith("lvl:"))
async def give_text(cb: CallbackQuery):
    await cb.answer()
    level = cb.data.split(":")[1]
    if level not in TEXTS:
        await cb.message.answer("Bu daraja topilmadi. /start bosing.")
        return
    wait = None
    if ai_available() and level not in PREFETCH:  # tayyor matn yo'q bo'lsa kutish xabari ko'rsatamiz
        wait = await cb.message.answer("⏳ Matn tayyorlanmoqda...")
    item, source = await get_text(level)
    CURRENT[cb.from_user.id] = {"text": item["text"], "title": item["title"], "level": level}
    b = InlineKeyboardBuilder()
    b.button(text="🔁 Boshqa matn", callback_data=f"lvl:{level}")
    b.button(text="📊 Daraja", callback_data="levels")
    b.adjust(2)
    if wait:
        await wait.delete()
    await cb.message.answer(
        f"{source}\n📖 {item['title']}\n\n{item['text']}\n\n"
        "🎙 Matnni ovoz chiqarib o'qing va voice message qilib yuboring.",
        reply_markup=b.as_markup(),
    )


# ---------- OVOZNI O'QISH ----------
def load_audio(source):
    data, sr = sf.read(source, dtype="float32", always_2d=True)
    data = data.mean(axis=1)  # stereo bo'lsa mono qilamiz
    if sr == 16000:
        return data
    if sr % 16000 == 0:  # Telegram voice odatda 48000 Hz
        f = sr // 16000
        n = len(data) // f * f
        return data[:n].reshape(-1, f).mean(axis=1).astype("float32")
    n = int(len(data) * 16000 / sr)
    return np.interp(np.linspace(0, len(data) - 1, n), np.arange(len(data)), data).astype("float32")


def transcribe(source) -> str:
    audio = load_audio(source)
    segments, _ = whisper.transcribe(
        audio,
        language="en",
        beam_size=1,                       # eng tez rejim (greedy)
        best_of=1,
        temperature=0.0,                   # qayta-qayta urinib sekinlashtirmaydi
        condition_on_previous_text=False,
    )
    return " ".join(s.text for s in segments)


def words(text: str) -> list[str]:
    return re.findall(r"[a-z']+", text.lower().replace("’", "'"))


# ---------- SO'ZLAR TAHLILI: o'qilishi va tushuntirish (internetsiz ham ishlaydi) ----------
try:  # lug'at kompyuterning o'zida (requirements.txt orqali o'rnatiladi), internet kerak emas
    import pronouncing as _pronouncing
except Exception:
    _pronouncing = None
try:  # ixtiyoriy zaxira: eng-to-ipa
    import eng_to_ipa as _eng_to_ipa
except Exception:
    _eng_to_ipa = None

WORD_CACHE_FILE = BASE / "word_cache.json"
try:
    WORD_CACHE: dict = json.loads(WORD_CACHE_FILE.read_text(encoding="utf-8"))
except Exception:
    WORD_CACHE = {}

SKIP_WORDS = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "at", "is", "it", "i",
              "my", "me", "we", "he", "she", "be", "do", "so", "as", "by", "if", "am", "us"}
MAX_HELP_WORDS = 8  # bir tahlilda eng ko'pi bilan nechta so'z tushuntiriladi

VOWELS = {"AA", "AE", "AH", "AO", "AW", "AY", "EH", "ER", "EY", "IH", "IY", "OW", "OY", "UH", "UW"}
ARPA_IPA = {
    "AA": "ɑ", "AE": "æ", "AO": "ɔ", "AW": "aʊ", "AY": "aɪ", "EH": "ɛ", "EY": "eɪ", "IH": "ɪ",
    "IY": "i", "OW": "oʊ", "OY": "ɔɪ", "UH": "ʊ", "UW": "u", "B": "b", "CH": "tʃ", "D": "d",
    "DH": "ð", "F": "f", "G": "ɡ", "HH": "h", "JH": "dʒ", "K": "k", "L": "l", "M": "m", "N": "n",
    "NG": "ŋ", "P": "p", "R": "r", "S": "s", "SH": "ʃ", "T": "t", "TH": "θ", "V": "v", "W": "w",
    "Y": "j", "Z": "z", "ZH": "ʒ",
}
ARPA_UZ = {
    "AA": "a", "AE": "e", "AH": "a", "AO": "o'", "AW": "av", "AY": "ay", "EH": "e", "ER": "er",
    "EY": "ey", "IH": "i", "IY": "iy", "OW": "ou", "OY": "oy", "UH": "u", "UW": "uu",
    "B": "b", "CH": "ch", "D": "d", "DH": "dh", "F": "f", "G": "g", "HH": "h", "JH": "j",
    "K": "k", "L": "l", "M": "m", "N": "n", "NG": "ng", "P": "p", "R": "r", "S": "s", "SH": "sh",
    "T": "t", "TH": "th", "V": "v", "W": "w", "Y": "y", "Z": "z", "ZH": "zh",
}
_STOPS = {"B", "P", "D", "T", "G", "K", "F", "V", "TH"}
_LIQUIDS = {"L", "R", "W", "Y"}


def save_word_cache():
    try:
        WORD_CACHE_FILE.write_text(json.dumps(WORD_CACHE, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass


def arpa_phones(word: str):
    """So'zning ARPAbet tovushlari (masalan: G R EY1 P S) yoki None."""
    if _pronouncing is None:
        return None
    try:
        res = _pronouncing.phones_for_word(word.lower())
        return res[0].split() if res else None
    except Exception:
        return None


def _base(p: str) -> str:
    return p.rstrip("012")


def _stress(p: str) -> str:
    return p[-1] if p and p[-1] in "012" else ""


def split_syllables(phones: list) -> list:
    vidx = [i for i, p in enumerate(phones) if _base(p) in VOWELS]
    if len(vidx) <= 1:
        return [phones]
    cuts = [0]
    for a, b in zip(vidx, vidx[1:]):
        n = b - a - 1  # ikki unli orasidagi undoshlar soni
        if n <= 1:
            cut = a + 1 if n == 1 else b
        elif n == 2 and (_base(phones[a + 1]) == "S" or
                         (_base(phones[a + 1]) in _STOPS and _base(phones[a + 2]) in _LIQUIDS)):
            cut = a + 1
        else:
            cut = a + 2
        cuts.append(cut)
    cuts.append(len(phones))
    return [phones[s:e] for s, e in zip(cuts, cuts[1:])]


def _ipa_phone(p: str) -> str:
    b, st = _base(p), _stress(p)
    if b == "AH":
        return "ʌ" if st in ("1", "2") else "ə"
    if b == "ER":
        return "ɝ" if st in ("1", "2") else "ɚ"
    return ARPA_IPA.get(b, "")


def _uz_phone(p: str) -> str:
    b, st = _base(p), _stress(p)
    if b == "AH":
        return "a" if st in ("1", "2") else "i"
    if b == "ER":
        return "er" if st in ("1", "2") else "ir"
    return ARPA_UZ.get(b, "")


def local_pron(word: str):
    """Internetsiz: IPA, o'zbekcha o'qilishi, bo'g'inlar soni va urg'u."""
    phones = arpa_phones(word)
    if not phones:
        return None
    syls = split_syllables(phones)
    ipa, uz_parts, stress_idx = "", [], 0
    for i, syl in enumerate(syls):
        sts = [_stress(p) for p in syl if _base(p) in VOWELS]
        mark = ""
        if len(syls) > 1:
            if "1" in sts:
                mark, stress_idx = "ˈ", i + 1
            elif "2" in sts:
                mark = "ˌ"
        ipa += mark + "".join(_ipa_phone(p) for p in syl)
        uz = "".join(_uz_phone(p) for p in syl)
        uz_parts.append(uz.upper() if (len(syls) > 1 and "1" in sts) else uz)
    return {
        "ipa": f"/{ipa}/",
        "reading": "-".join(uz_parts),
        "syllables": len(syls),
        "stress": stress_idx,
        "phones": [_base(p) for p in phones],
    }


def phones_of_text(text: str):
    seq = []
    for w in text.split():
        ph = arpa_phones(w)
        if not ph:
            return None
        seq += ph
    return seq


def _uz_seq(base_phones: list) -> str:
    return "".join(ARPA_UZ.get(p, "") for p in base_phones)


def explain_diff(exp_phones: list, got_phones: list) -> list:
    sm = difflib.SequenceMatcher(a=exp_phones, b=got_phones, autojunk=False)
    notes = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "replace":
            notes.append(f"'{_uz_seq(exp_phones[i1:i2])}' o'rniga '{_uz_seq(got_phones[j1:j2])}' aytilgan")
        elif tag == "delete":
            notes.append(f"'{_uz_seq(exp_phones[i1:i2])}' tovushi tushib qolgan")
        elif tag == "insert":
            notes.append(f"ortiqcha '{_uz_seq(got_phones[j1:j2])}' tovushi qo'shilgan")
    return notes[:3]


def local_tips(word: str, base_phones, pron) -> list:
    w, tips = word.lower(), []
    if w.startswith("kn"):
        tips.append("Boshidagi 'k' aytilmaydi (knee, know).")
    if w.startswith("wr"):
        tips.append("Boshidagi 'w' aytilmaydi (write, wrong).")
    if "ght" in w:
        tips.append("'gh' aytilmaydi: 'ght' faqat 't' deb o'qiladi (night, light).")
    if w.endswith("mb"):
        tips.append("Oxirgi 'b' aytilmaydi (climb, lamb).")
    if w.endswith(("tion", "sion", "tions", "sions")):
        tips.append("'-tion' qo'shimchasi 'shn' deb o'qiladi (nation).")
    if "ough" in w:
        tips.append("'ough' har xil o'qiladi (through, though, tough): so'zni alohida yodlang.")
    if w.endswith("ed") and len(w) > 4:
        tips.append("'-ed' oxiri t, d yoki id bo'lib o'qiladi (worked = workt, wanted = wantid).")
    if w.endswith("e") and len(w) > 3 and base_phones and base_phones[-1] not in VOWELS:
        tips.append("Oxirgi 'e' aytilmaydi, u oldingi unlini cho'zadi (make, like).")
    if base_phones:
        ph = set(base_phones)
        if "TH" in ph or "DH" in ph:
            tips.append("'th': tilni tishlar orasiga qo'yib, havo chiqaring. O'zbek tilida bunday tovush yo'q.")
        if "W" in ph:
            tips.append("'w': lablarni dumaloq qilib ayting, 'v' emas.")
        if "V" in ph:
            tips.append("'v': pastki labni yuqori tishlarga tegizib ayting.")
        if "NG" in ph:
            tips.append("'ng' burun orqali aytiladi, oxirida 'g' ni alohida aytmang.")
        if "R" in ph:
            tips.append("'r': til uchi tanglayga tegmaydi, o'zbekchadagidek titramaydi.")
        if "HH" in ph:
            tips.append("'h': yengil nafas bilan, bo'g'izdan emas.")
        if "AE" in ph:
            tips.append("'e' (æ): og'izni keng ochib, 'e' va 'a' orasida ayting.")
        if "IY" in ph and "IH" not in ph:
            tips.append("Cho'ziq 'iy' va qisqa 'i' ni farqlang (sheep / ship).")
        if "IH" in ph and "IY" not in ph:
            tips.append("Qisqa 'i' ni cho'zmang (ship, sit).")
    if pron and pron["syllables"] > 1 and pron["stress"]:
        tips.append(f"Urg'u {pron['stress']}-bo'g'inga tushadi (katta harflar bilan yozilgan).")
    return tips[:2]


async def gemini_word_info(new_words: list) -> dict:
    prompt = (
        "You are an English pronunciation coach for Uzbek speakers. "
        "For each English word below give: "
        "ipa (IPA transcription written between slashes), "
        "reading (how to read the word using Uzbek Latin letters, split into syllables with hyphens, "
        "the stressed syllable in CAPITAL letters), "
        "meaning (short Uzbek translation), "
        "tip (one short Uzbek sentence, at most 12 words, with a pronunciation tip). "
        f"Words: {json.dumps(new_words)}. "
        'Reply ONLY with JSON in this form: {"word": {"ipa": "...", "reading": "...", '
        '"meaning": "...", "tip": "..."}}'
    )
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 2048},
    }
    headers = {"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"}
    for model in GEMINI_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        async with SESSION.post(url, headers=headers, json=body) as r:
            if r.status != 200:
                err = await r.text()
                print(f"Gemini xato ({model}) {r.status}: {err[:300]}")
                if r.status == 429:
                    ai_cooldown()
                    raise RuntimeError("Bepul limit tugadi")
                continue
            data = await r.json()
        parts = data["candidates"][0]["content"]["parts"]
        raw = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        s, e = raw.find("{"), raw.rfind("}")
        return json.loads(raw[s:e + 1])
    raise RuntimeError("Hech bir Gemini modeli ishlamadi")


async def get_word_info(word_list: list):
    """Tarjima va qo'shimcha izoh: avval cache, keyin (limit bo'lsa) Gemini. Limit tugasa ham bot ishlaydi."""
    need = [w for w in word_list if w not in WORD_CACHE]
    ai_error = None
    if need and ai_available():
        try:
            data = await gemini_word_info(need)
            data = {str(k).lower(): v for k, v in data.items()}
            for w in need:
                info = data.get(w)
                if isinstance(info, dict):
                    WORD_CACHE[w] = {k: str(info.get(k, "")).strip() for k in ("ipa", "reading", "meaning", "tip")}
            save_word_cache()
        except Exception as e:
            ai_error = str(e)
            logging.warning("So'z tarjimasi olinmadi (%s)", e)
    elif need and AI_ON:
        ai_error = "AI limiti vaqtincha tugagan"
    infos = {w: WORD_CACHE.get(w) or {} for w in word_list}
    return infos, ai_error


def format_word_help(items: list, infos: dict, ai_error) -> str:
    lines = ["📖 Xato so'zlar tahlili (o'qilishi va tushuntirish)"]
    missing_meaning = False
    no_engine = _pronouncing is None and _eng_to_ipa is None
    for w, heard, kind in items:
        info = infos.get(w) or {}
        pron = local_pron(w)
        base_ph = pron["phones"] if pron else None

        ipa = pron["ipa"] if pron else (info.get("ipa") or "")
        if not ipa and _eng_to_ipa is not None:
            try:
                res = _eng_to_ipa.convert(w)
                ipa = "" if "*" in res else f"/{res}/"
            except Exception:
                ipa = ""
        reading = pron["reading"] if pron else (info.get("reading") or "")

        lines.append("")
        lines.append(f"🔹 {w}" + (f"   {ipa}" if ipa else ""))
        if reading:
            lines.append(f"   🗣 O'qilishi: {reading}")
        if info.get("meaning"):
            lines.append(f"   🇺🇿 Ma'nosi: {info['meaning']}")
        else:
            missing_meaning = True

        if kind == "wrong" and heard:
            hp_raw = phones_of_text(heard)
            hear_line = f"   ❌ Siz aytdingiz: {heard}"
            if hp_raw:
                hear_line += "  (" + "".join(_uz_phone(p) for p in hp_raw) + ")"
            lines.append(hear_line)
            if base_ph and hp_raw:
                for note in explain_diff(base_ph, [_base(p) for p in hp_raw]):
                    lines.append(f"   🔎 {note}")
        elif kind == "missed":
            lines.append("   ⚠️ Bu so'z tushib qolgan edi")

        tips = local_tips(w, base_ph, pron)
        if not tips and info.get("tip"):
            tips = [info["tip"]]
        for t in tips:
            lines.append(f"   💡 {t}")

    notes = []
    if no_engine:
        notes.append("O'qilish lug'ati o'rnatilmagan (requirements.txt dagi pronouncing).")
    if missing_meaning:
        if not AI_ON:
            notes.append("So'zlarning tarjimasi uchun GEMINI_API_KEY kerak.")
        elif ai_error:
            notes.append("Tarjima hozir olinmadi (AI kunlik limiti tugagan bo'lishi mumkin). O'qilishi va izohlar esa internetsiz ko'rsatildi.")
    if notes:
        lines.append("")
        lines += [f"ℹ️ {n}" for n in notes]
    return "\n".join(lines)


def analyze(expected_text: str, heard_text: str, seconds: float):
    exp, got = words(expected_text), words(heard_text)
    sm = difflib.SequenceMatcher(a=exp, b=got, autojunk=False)
    correct, wrong, missed, hard = 0, [], [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            correct += i2 - i1
        elif tag == "replace":
            heard_span = " ".join(got[j1:j2])
            wrong.append(f"• {' '.join(exp[i1:i2])}  →  eshitildi: {heard_span}")
            exp_span, got_span = exp[i1:i2], got[j1:j2]
            for k, w in enumerate(exp_span):
                if len(exp_span) == len(got_span):
                    h = got_span[k]  # so'zma-so'z juftlaymiz
                else:  # uzunliklar farq qilsa, eng o'xshash so'zni olamiz
                    best = max(got_span, key=lambda g: difflib.SequenceMatcher(a=w, b=g).ratio())
                    h = best if difflib.SequenceMatcher(a=w, b=best).ratio() >= 0.4 else ""
                hard.append((w, h, "wrong"))
        elif tag == "delete":
            missed.append(" ".join(exp[i1:i2]))
            for w in exp[i1:i2]:
                hard.append((w, "", "missed"))
    acc = round(100 * correct / max(len(exp), 1))
    msg = [f"✅ To'g'ri o'qilgan so'zlar: {acc}% ({correct}/{len(exp)})"]
    if wrong:
        msg.append("\n❌ Xato yoki noaniq aytilgan:\n" + "\n".join(wrong[:15]))
    if missed:
        msg.append("\n⚠️ Tushib qolgan so'zlar:\n" + ", ".join(missed[:20]))
    if not wrong and not missed:
        msg.append("\n🎉 Ajoyib, xatosiz o'qidingiz!")
    msg.append(f"\n🗣 Bot eshitgan matn:\n{heard_text.strip()}")
    msg.append(f"\n⏱ Tahlil vaqti: {seconds:.1f} soniya")

    # tushuntirish uchun so'zlar: takrorlanmagan, juda qisqa/oddiy so'zlarsiz, xatolari birinchi
    seen, picked = set(), []
    for item in sorted(hard, key=lambda x: x[2] != "wrong"):
        w = item[0]
        if w in seen or w in SKIP_WORDS or len(w) < 3:
            continue
        seen.add(w)
        picked.append(item)
    return "\n".join(msg), acc, picked[:MAX_HELP_WORDS]


BUSY: set = set()                   # hozir tahlil qilinayotgan foydalanuvchilar
TRANSCRIBE_LOCK = asyncio.Lock()    # Whisper bir vaqtda bitta ovozni ishlaydi (qolganlari navbatda)
MAX_VOICE_SECONDS = 120             # juda uzun ovozlar xotirani to'ldirmasligi uchun


@router.message(F.voice)
async def on_voice(m: Message):
    uid = m.from_user.id
    cur = CURRENT.get(uid)
    if not cur:
        await m.answer("Avval matn tanlang: /start")
        return
    if m.voice.duration and m.voice.duration > MAX_VOICE_SECONDS:
        await m.answer(f"Ovoz juda uzun ({m.voice.duration} soniya). {MAX_VOICE_SECONDS} soniyadan qisqa yuboring.")
        return
    if uid in BUSY:
        await m.answer("Oldingi ovozingiz hali tahlil qilinyapti, biroz kuting.")
        return
    BUSY.add(uid)
    try:
        await process_voice(m, cur)
    finally:
        BUSY.discard(uid)


async def process_voice(m: Message, cur: dict):
    uid = m.from_user.id
    wait = await m.answer("⏳ Tahlil qilyapman...")
    t0 = time.perf_counter()
    try:
        buf = io.BytesIO()  # diskka yozmasdan, xotiraning o'zida ishlaymiz
        await m.bot.download(m.voice, destination=buf)
        buf.seek(0)
        if not whisper_ready.is_set():
            await wait.edit_text("⏳ Whisper modeli hali yuklanmoqda, biroz kuting...")
            await whisper_ready.wait()
        if whisper is None:
            await wait.edit_text(
                "Whisper modeli yuklanmadi (internet bilan muammo bo'lishi mumkin). "
                f"Birozdan keyin qayta urinib ko'ring.\nSabab: {whisper_error}"
            )
            return
        if TRANSCRIBE_LOCK.locked():
            await wait.edit_text("⏳ Boshqa ovozlar tahlil qilinyapti, navbatdasiz...")
        async with TRANSCRIBE_LOCK:
            heard = await asyncio.to_thread(transcribe, buf)
        msg, acc, hard = analyze(cur["text"], heard, time.perf_counter() - t0)

        prev = [r["acc"] for r in user_results(uid)]
        if prev and acc > max(prev):
            msg = "🏅 Yangi rekord!\n\n" + msg
        RESULTS.append({
            "ts": int(time.time()), "uid": uid, "name": m.from_user.first_name or "Noma'lum",
            "level": cur["level"], "title": cur["title"], "acc": acc,
        })
        save_results()

        b = InlineKeyboardBuilder()
        b.button(text="🔁 Boshqa matn", callback_data=f"lvl:{cur['level']}")
        b.button(text="🏆 Reyting", callback_data="rating")
        b.adjust(2)
        await wait.edit_text(msg, reply_markup=b.as_markup())  # asosiy tahlil darrov chiqadi
    except Exception as e:
        logging.exception("Tahlilda xato")
        await wait.edit_text(f"Xato yuz berdi: {e}")
        return

    # ikkinchi xabar: xato so'zlarning o'qilishi va tushuntirishi
    if hard:
        try:
            help_msg = await m.answer("⏳ Xato so'zlar tushuntirilmoqda...")
            infos, ai_error = await get_word_info([w for w, _, _ in hard])
            await help_msg.edit_text(format_word_help(hard, infos, ai_error))
        except Exception:
            logging.exception("So'zlar tahlilida xato")


# ---------- RENDER UCHUN VEB-PORT ----------
from aiohttp import web


async def start_web():
    """Render uchun: port ochib turadi (aks holda Render xizmatni to'xtatadi)."""
    port = os.getenv("PORT")
    if not port:
        return
    app = web.Application()
    app.router.add_get("/", lambda request: web.Response(text="Bot ishlayapti"))
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(port)).start()
    print(f"Veb-port ochildi: {port}")


async def main():
    global SESSION
    SESSION = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=45))
    await start_web()
    bot = Bot(TOKEN)
    dp = Dispatcher()
    dp.include_router(router)
    loader = asyncio.create_task(load_whisper())  # fonda yuklanadi
    try:
        await bot.set_my_commands([
            BotCommand(command="start", description="Mashqni boshlash"),
            BotCommand(command="rating", description="Reyting jadvali"),
            BotCommand(command="help", description="Bot haqida ma'lumot"),
        ])
        mode = "AI matnlar (Gemini) yoqilgan 🤖" if AI_ON else "tayyor matnlar 📚"
        if MY_ID:
            await bot.send_message(MY_ID, f"✅ Bot ishga tushdi ({mode}). /start yozing.")
    except Exception as e:
        print(f"Ogohlantirish: sizga xabar yuborib bo'lmadi ({e}). "
              "Botingizga Telegram'da bir marta /start yozing va MY_ID to'g'riligini tekshiring.")
    if _pronouncing is None and _eng_to_ipa is None:
        print("Eslatma: o'qilish lug'ati yo'q (pronouncing o'rnatilmagan).")
    else:
        print("O'qilish lug'ati: tayyor.")
    print("Bot ishlayapti. To'xtatish: Ctrl + C")
    try:
        await dp.start_polling(bot)
    finally:
        loader.cancel()
        await SESSION.close()


if __name__ == "__main__":
    asyncio.run(main())