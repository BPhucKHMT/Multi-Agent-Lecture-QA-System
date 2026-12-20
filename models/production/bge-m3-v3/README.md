---
tags:
- sentence-transformers
- sentence-similarity
- feature-extraction
- dense
- generated_from_trainer
- dataset_size:25194
- loss:CachedMultipleNegativesRankingLoss
base_model: BAAI/bge-m3
widget:
- source_sentence: What does the gradient during parameter updates actually tell us
    about the direction in which the model parameters move?
  sentences:
  - . above is the predicted probability for the sample. The first step is to initialize
    the model parameters, specifically W and B, with initial values that can be zero
    or a small random number. Next is an iterative process of updating these parameters
    based on the gradient until convergence. In each iteration, we compute the derivative
    of the cost function with respect to each parameter W and B as shown on screen.
    This gradient value indicates the direction of change of the cost function if
    we adjust the parameters. So to reduce the cost function, we update W and B in
    the opposite direction
  - with respect to y, this is a constant so the derivative is 0 minus 2y minus 6,
    and the derivative of x with respect to y is 5y minus 2y minus 6. This is the
    gradient vector with respect to variables x and y. This is x and y, and this is
    our result. Deep learning models are all based on the theory or notation of the
    gradient. The goal of the gradient is to determine how each component of our vector,
    each component x1, x2 through xn, affects the increase or decrease of the function.
    Once we determine that influence, we update x1, x2, xn so that f moves toward
    its minimum or maximum value, and the increase and decrease of the gradient in
    this model
  - Next we will review calculus. If linear algebra is the tool that helps us transform
    data, then calculus provides us with a tool to represent sequences and transformations,
    and at the same time it is a tool that helps us solve optimization problems. Especially
    in this course, advanced machine learning, we rely on gradient-based models,
    meaning we use a vector of derivatives to update parameters and train the model.
    In that case, we have another tool which is the derivative, and the derivative
    initially helps us analyze the function and then helps us find its minimum points
  - . And finally, this optimization problem is usually solved using the Gradient
    Descent algorithm, which helps the model adjust parameters step by step to get
    close to the global minimum of the cost function.
  - very small. For example, a number less than one. When we multiply numbers less
    than one together, they tend toward zero. In the process of updating our parameters,
    the goal of updating these parameters is to make our derivative smaller and smaller,
    and gradient descent means the derivative keeps decreasing. As the derivative
    decreases, these components keep getting smaller and smaller, which leads to
    small numbers multiplied together approaching 0. And when the derivative is approximately
    0, meaning the update step theta barely updates, it barely updates at all, that
    is the vanishing gradient phenomenon, which will make the training process
  - . From this starting point, we update the parameters step by step based on the
    gradient, meaning the slope of the function at the current position. The gradient
    tells us the direction and magnitude of the change. To reduce the cost function,
    we adjust the parameters in the opposite direction of the gradient. The size of
    each adjustment step is controlled by a hyperparameter called the learning rate,
    denoted as alpha. The learning rate decides whether each update takes a large
    or small step on the way down the valley
- source_sentence: How do we compute the derivative of the function fxi?
  sentences:
  - . derivative of f with respect to theta, derivative of f with respect to theta
    n. In machine learning models we build with parameters theta, but to use the
    machine learning model we use variables f and x here. Here we have an example;
    what is fxi equal to? For the function given above, the gradient of f with respect
    to x is a vector of the derivative of f with respect to x and the derivative of
    f with respect to y. The derivative with respect to x is 5y minus 14x, while the
    rest is constant with respect to x so it drops out, plus 3. The derivative of
    f with respect to y is 5x; with respect to y this is constant so the derivative
    is 0 minus 2y minus 6 and the derivative of x
  - we expand it here, treating f1 i as a variable. Then we expand it into z times
    that variable, meaning z times f1, and f1 is equal to x plus i. Then we compute
    the derivative. The derivative is d of f1 with respect to i. The derivative of
    f1 with respect to i is 1, because with respect to i, x is a constant. D of f2
    with respect to f1 is the derivative of this formula, and the derivative of this
    formula is z. So we have the derivative of f with respect to i equal to the derivative
    of f2 with respect to f1 times the derivative of f1 with respect to i. Since f2
    with respect to f1 is z and df1 with respect to i is 1, it equals z. Similarly,
    we compute the derivative of f with respect to z. Then
  - . Here is an example. Here we have f where fx is x squared plus 1, and gx is
    sin x. Then the composite function of the two functions above is denoted y equals
    g of fx. We perform the f operation first. F first means we compute x squared
    plus 1 first, then pass it into the sin function afterward. Here we have some
    exercises you can easily do on your own. Next we will learn about derivatives,
    as mentioned earlier. This is one of the important tools that helps us find the
    optimal model
  - . And as mentioned before, our model is a chain of functions, a chain of transformations
    or a chain of functions. Therefore, another very important tool is the derivative
    of a composite function. Next we will learn about types of mathematical functions.
    Represented simply, we can write y as a function equal to fx, with x as the input
    variable and y as the value of this function. Another way to represent it is as
    a diagram, where we have an input x, and through the function f we compute the output
    value fx. This is the result of a transformation by function F with input information
    x. Here we are just reviewing the concept
  - z times xx, which in this case is f1. We substitute f1 with this formula, x plus
    i. Then the derivative of f1 with respect to x—note that here we are only considering
    variable x. We do the same thing for variable i; how do we do it? The derivative
    of f1 with respect to x is 1 because with respect to x, i is a constant. Then
    what is the derivative of f2 with respect to f1? That means we compute the derivative
    of this with respect to x. With respect to variable x, z is a constant, so the
    derivative of this is z. The derivative of f2 with respect to f1
  - diffusion models, we need to review the concept of integration a little bit,
    but from a programming perspective we do not need to use integration; instead
    we rely heavily on summing functions over ranges of values, the value domain.
    Here we have an example function fxi like this, and we compute the derivative
    of fxi with respect to x which equals 4x, and the derivative of f with respect
    to y which equals minus 3. Finally, we will learn about the concept of gradient.
    This entire course relies on gradients to build models, called gradient-based
    models, meaning these models all use the gradient as a tool to
- source_sentence: Is there a way to access and update values in a NumPy array,
    and what should we keep in mind?
  sentences:
  - let us predict together. For example, we compute the value at 7; when we trace
    up and project over here, it should be around 27 or 28 to be right. Now we pass
    in the value 7. Wait, it reports an error on this line, saying we cannot pass a
    scalar value, we must pass a NumPy array np.array x.reshape(-1, 1) where x is
    7. Let us run it. Then it will be 28, just as we predicted earlier; if the value
    7 projects onto this line and then over here, it should give 27-28, and our model
    gives 28.6. So through this demo, we have implemented the Linear Regression model
    in 3 versions
  - . For example, `int64`. Let us run it here. Our data types are `int64`, `float64`,
    and floating point—well, integer `int64`. And since it is an array, it supports
    computational and arithmetic operations. Here we have an important note; if our
    NumPy array already has built-in functions implemented, we should prefer using
    those instead of reimplementing them ourselves. Here we see that the function to
    sum all elements in array A with 100 million elements, with 100 million elements,
    if we run this command it only takes us 76 ms
  - what the data type of a is, and what the size along each dimension or the dimension
    of a is, we have the command a.shape. Then we want to access the first three
    elements; the way we access them is the same as in a list, using a bracket 0, a bracket
    1, and a[2]. And the way we change the value is also similar to a list, where A0 equals
    5. And after we finish updating a, what value will we get? We print it to the
    screen. Here we print it; the type of A is NumPy array ndarray, where nd stands
    for n-dimensional (number of dimensions) and array is the array type. In this
    example we see this is a vector, so the number of
  - . Then we visualize it and see how that data is displayed on screen. Another
    very important part of this NumPy library that is also used very frequently is
    array shape and reshape. Array shape is the mechanism, the attribute that tells
    us how large our array is, how many dimensions it has, and the size along each
    dimension. For example, this is an array with 1 dimension and size 3 along that
    dimension, so it will be 3. For this array, what will its shape be? The shape
    here will be 2 3, meaning this is a two-dimensional array
  - . Something like that, so it saves us space and makes our statements more concise.
    The first steps when we learn it are how to initialize an array. In the list data
    type, elements can have different data types, right? But in a NumPy array, all
    elements must have the same data type. For example, here we see we are initializing
    a one-dimensional array with integer values 1, 2, 3 in order. When we create it,
    we get a NumPy array with values like this. And what happens if we mix
  - . As for data types, what data types does NumPy support when we build an array?
    In an array, one property must be satisfied; all values within the same array
    must have the same data type. So what data types does a NumPy array support?
    For example, a NumPy array supports integer, floating-point, or boolean data
    types. Besides these types, are there any others? NumPy also supports copy and
    view operations on data. Copy means creating a new object from an old array, or
    cloning our data
- source_sentence: What role do xlim and ylim play in separating data classes?
  sentences:
  - here and it touches the blue points, then the distance from the left boundary
    to the right boundary is called the margin, and the points lying on the left and
    right boundaries are support vectors. This image illustrates all 3 concepts we
    talked about above. For the data, we will consider a simple situation first, where
    our data has a linear relationship, or Linear Data, meaning data that can be
    separated by 1 hyperplane. Looking at this image intuitively, we see it can be
    divided into 2 parts by 1 straight line. So SVM classification on **linear** data
    for a dataset of 2 classes, for example here we have 2
  - . In regression, the output of our function is a continuous predicted value.
    Estimating these classification or regression functions is based on pairs of data,
    data pairs with labels, where the label in this case is the value Y. Y here is
    called the label. In the example figure here, we see the points are assigned two
    labels, a circle and an X, corresponding to the two classes. Our training dataset
    consists of x1, y1, where the superscript indicates the index of the data sample.
    This is the first data sample
  - . Oh, because it was too fast it diverged. It kept bouncing back and forth and
    diverged. Here we will set it back to 0.01, and for x here maybe we only take
    the range from -30 to about 5. Oh, we got it mixed up here. This is xlim and
    this should be ylim. So our vertical axis should be from -50 to about 5. We see
    our model is trying to fit. We see it increasingly fitting the points, bending
    the curve to pass through our points. Similarly, here it also tries to bend the
    curve to pass through our points
  - Next we come to one of the famous algorithms for clustering, which is the K-means
    algorithm. K-means is one of the algorithms voted among the top 10 algorithms
    in the field of data mining and is used very widely. K-means is a partitioning
    clustering algorithm. We denote our set of data points as D, where D consists
    of M data samples X1, X2 through XM. In this, xy is a vector in real-valued space
    and xy belongs to R, where R is the number of attributes or dimensions of our
    data. That is, XY is an R-dimensional vector
  - . And similarly for ylim, we will set it from 0 to 4. Same up here. We see that
    when we fix xlim and ylim (the axis limits), it will not distort our plot frame.
    At first, it is way down at the bottom. Our model, our boundary line, lies way
    at the bottom. Then we see it gradually translates upward toward this area. After
    that it rotates to split it into two. Here we can slow it down a bit to visualize
    how it runs. We raise it to about 0.3, about three times slower
  - . That is a criterion for splitting into better regions. However, for classification
    problems we have 2 other metrics, the Gini index and entropy. These 2 metrics
    can evaluate whether a tree classifies well or not. More specifically, the Gini
    index is defined by the following formula. Suppose we have a fixed data region.
    Here we can imagine that data region contains 3 data points for a classification
    problem with X and O. Say there are 2 classes. When substituting into the Gini
    formula, we have the first class O with occurrence probability 1 for instance,
    so the first term is 0. The second class is X, and we substitute
- source_sentence: Does the index affect the predicted label, and why should we care
    about this?
  sentences:
  - . pyplot as plt, and we will use the imshow function with variable x, where x
    has dimensions 60,000 x 28 x 28. Along the first dimension we pick a position,
    which is the index, and in this case we set index equal to 123, an arbitrary number
    between 0 and 60,000. The remaining components are colons, meaning we take the
    entire content of the image to display it. Then when we run it, we see that this
    image looks like the digit 7. To know exactly what its label is, we print the
    label of that data. Here we take
  - . In regression, the output of our function is a continuous predicted value.
    Estimating these classification or regression functions is based on pairs of data,
    data pairs with labels, where the label in this case is the value Y. Y here is
    called the label. In the example figure here, we see the points are assigned two
    labels, a circle and an X, corresponding to the two classes. Our training dataset
    consists of x1, y1, where the superscript indicates the index of the data sample.
    This is the first data sample
  - . That is, we take the entire content of the image to display it. Then when we
    run it, we see that this image looks like the digit 7. To know exactly what its
    label is, we print the label of that data. Here we take y_train and pass in the
    index. Right, as predicted, the label of this data is 7, and we can change these
    indices, for example to 10,000. Then the corresponding label is 3. Next, we preprocess
    and normalize our X_train and X_test data
  - is the distance to the city center. These are the variables that help us make
    the prediction. The label of a data sample is the value Y
  - . Then when we run it, we see that this image looks like the digit 7. To know
    exactly what its label is, we print the label of that data. Here we take y_train
    and pass in the index. Right, as predicted, the label of this data is 7. And we
    can change these indices, for example to 10,000. Then the corresponding label
    is 3. Next, we preprocess and normalize our X_train and X_test data. Instead of
    keeping the value range from 0 to 255, we map it to the value range from 0 to 1
  - . Here we put predict, the predicted label is y_pred. And here is the actual
    label. Here we parameterize this index as idx equal to 100 for example, and
    we put idx here. In the vast majority of cases we see the accuracy is very high.
    We try many different labels, and the predicted and actual labels match. Now
    in the model we see there are many different modules. At this point we do not
    yet understand the role of each module
pipeline_tag: sentence-similarity
library_name: sentence-transformers
---

# SentenceTransformer based on BAAI/bge-m3

This is a [sentence-transformers](https://www.SBERT.net) model finetuned from [BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3). It maps sentences & paragraphs to a 1024-dimensional dense vector space and can be used for semantic textual similarity, semantic search, paraphrase mining, text classification, clustering, and more.

> **Note on corpus language:** The reported similarity scores and training metrics in this model card were originally measured on the Vietnamese CS431 lecture samples before the displayed examples in the YAML `widget`, inference snippet, and `Training Dataset` sections were translated to English.

## Model Details

### Model Description
- **Model Type:** Sentence Transformer
- **Base model:** [BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3) <!-- at revision 5617a9f61b028005a4858fdac845db406aefb181 -->
- **Maximum Sequence Length:** 384 tokens
- **Output Dimensionality:** 1024 dimensions
- **Similarity Function:** Cosine Similarity
<!-- - **Training Dataset:** Unknown -->
<!-- - **Language:** Unknown -->
<!-- - **License:** Unknown -->

### Model Sources

- **Documentation:** [Sentence Transformers Documentation](https://sbert.net)
- **Repository:** [Sentence Transformers on GitHub](https://github.com/huggingface/sentence-transformers)
- **Hugging Face:** [Sentence Transformers on Hugging Face](https://huggingface.co/models?library=sentence-transformers)

### Full Model Architecture

```
SentenceTransformer(
  (0): Transformer({'max_seq_length': 384, 'do_lower_case': False, 'architecture': 'XLMRobertaModel'})
  (1): Pooling({'word_embedding_dimension': 1024, 'pooling_mode_cls_token': True, 'pooling_mode_mean_tokens': False, 'pooling_mode_max_tokens': False, 'pooling_mode_mean_sqrt_len_tokens': False, 'pooling_mode_weightedmean_tokens': False, 'pooling_mode_lasttoken': False, 'include_prompt': True})
  (2): Normalize()
)
```

## Usage

### Direct Usage (Sentence Transformers)

First install the Sentence Transformers library:

```bash
pip install -U sentence-transformers
```

Then you can load this model and run inference.
```python
from sentence_transformers import SentenceTransformer

# Download from the 🤗 Hub
model = SentenceTransformer("sentence_transformers_model_id")
# Run inference
# Note: Similarity scores below were originally measured on the Vietnamese CS431 lecture samples before these displayed examples were translated to English.
sentences = [
    'Does the index affect the predicted label, and why should we care about this?',
    '. That is, we take the entire content of the image to display it. Then when we run it, we see that this image looks like the digit 7. To know exactly what its label is, we print the label of that data. Here we take y_train and pass in the index. Right, as predicted, the label of this data is 7, and we can change these indices, for example to 10,000. Then the corresponding label is 3. Next, we preprocess and normalize our X_train and X_test data',
    '. pyplot as plt, and we will use the imshow function with variable x, where x has dimensions 60,000 x 28 x 28. Along the first dimension we pick a position, which is the index, and in this case we set index equal to 123, an arbitrary number between 0 and 60,000. The remaining components are colons, meaning we take the entire content of the image to display it. Then when we run it, we see that this image looks like the digit 7. To know exactly what its label is, we print the label of that data. Here we take',
]
embeddings = model.encode(sentences)
print(embeddings.shape)
# [3, 1024]

# Get the similarity scores for the embeddings
similarities = model.similarity(embeddings, embeddings)
print(similarities)
# tensor([[1.0000, 0.4708, 0.3935],
#         [0.4708, 1.0000, 0.4565],
#         [0.3935, 0.4565, 1.0000]])
```

<!--
### Direct Usage (Transformers)

<details><summary>Click to see the direct usage in Transformers</summary>

</details>
-->

<!--
### Downstream Usage (Sentence Transformers)

You can finetune this model on your own dataset.

<details><summary>Click to expand</summary>

</details>
-->

<!--
### Out-of-Scope Use

*List how the model may foreseeably be misused and address what users ought not to do with the model.*
-->

<!--
## Bias, Risks and Limitations

*What are the known or foreseeable issues stemming from this model? You could also flag here known failure cases or weaknesses of the model.*
-->

<!--
### Recommendations

*What are recommendations with respect to the foreseeable issues? For example, filtering explicit content.*
-->

## Training Details

### Training Dataset

#### Unnamed Dataset

* Size: 25,194 training samples
* Columns: <code>sentence_0</code>, <code>sentence_1</code>, <code>sentence_2</code>, <code>sentence_3</code>, <code>sentence_4</code>, <code>sentence_5</code>, and <code>sentence_6</code>
* Approximate statistics based on the first 1000 samples:
  |         | sentence_0                                                                         | sentence_1                                                                           | sentence_2                                                                           | sentence_3                                                                           | sentence_4                                                                           | sentence_5                                                                           | sentence_6                                                                           |
  |:--------|:-----------------------------------------------------------------------------------|:-------------------------------------------------------------------------------------|:-------------------------------------------------------------------------------------|:-------------------------------------------------------------------------------------|:-------------------------------------------------------------------------------------|:-------------------------------------------------------------------------------------|:-------------------------------------------------------------------------------------|
  | type    | string                                                                             | string                                                                               | string                                                                               | string                                                                               | string                                                                               | string                                                                               | string                                                                               |
  | details | <ul><li>min: 11 tokens</li><li>mean: 21.69 tokens</li><li>max: 40 tokens</li></ul> | <ul><li>min: 27 tokens</li><li>mean: 161.79 tokens</li><li>max: 232 tokens</li></ul> | <ul><li>min: 13 tokens</li><li>mean: 159.82 tokens</li><li>max: 227 tokens</li></ul> | <ul><li>min: 15 tokens</li><li>mean: 162.71 tokens</li><li>max: 226 tokens</li></ul> | <ul><li>min: 13 tokens</li><li>mean: 162.44 tokens</li><li>max: 226 tokens</li></ul> | <ul><li>min: 13 tokens</li><li>mean: 164.14 tokens</li><li>max: 222 tokens</li></ul> | <ul><li>min: 13 tokens</li><li>mean: 164.06 tokens</li><li>max: 224 tokens</li></ul> |
* Samples (displayed examples translated to English; reported similarity scores and training metrics were originally measured on the Vietnamese CS431 lecture samples):
  | sentence_0                                                                                                         | sentence_1                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | sentence_2                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | sentence_3                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | sentence_4                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | sentence_5                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | sentence_6                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
  |:-------------------------------------------------------------------------------------------------------------------|:-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|:-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|:-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|:-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|:-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|:-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
  | <code>Are there methods to separate two color classes using curves in data space?</code>                           | <code>. So for artificial neural networks, we need an experimental dataset. Specifically here, it is a dataset consisting of two nested circles. With this dataset of two colors, red and blue, that we see here, this is a dataset with non-linear properties. Where do the non-linear properties show up? They show up in the fact that we cannot separate these red and blue sets using only a single straight line. We see that with this line it can only separate a red region from a region that contains both red and blue. Or this line, where we see it divides into two parts</code>                                                                                                          | <code>into 2, this is a new hyperplane in a new space; instead of finding it in the original space we find it in a transformed space. Thus, in situations where data is not linear, or non-linear, our data cannot be completely separated by a single straight line or hyperplane in the original space. Here we have several situations: on the left is Linearly Separable, meaning we can find a hyperplane to split it into 2, while the 2 situations on the right are Non-linearly Separable, where these points are separated by curves like this, or in this situation by a closed curve like this</code>                                                                                             | <code>traditional models previously were only effective on linearly separable data, meaning we could only draw a straight line to split it into two parts. This is a linear boundary separating the yellow, orange, and blue points. However, in practice our data usually has very complex relationships and is often non-linear. For example, image data and text data for recognizing images or classifying text are problems without a linear relationship. In the left figure here we see two sets, blue and orange, and it is impossible to</code>                                                                                                                                                       | <code>. Or this line, where we see it divides into two parts. However, both parts contain both red and blue points. So clearly it cannot be separated by a single straight line. To separate it, we need a curve like this to divide it into two parts. In this non-linear dataset, note that this is only an initial simple dataset and not yet very complex. In more complex problems, the non-linearity and zigzag boundary are much stronger than this. This is just a simple dataset</code>                                                                                                                                                                                                         | <code>here and it touches the blue points, then the distance from the left boundary to the right boundary is called the margin, and the points lying on the left and right boundaries are support vectors. This image illustrates all 3 concepts we talked about above. For the data, we will consider a simple situation first: our data has a linear relationship, or Linear Data, meaning data that can be separated by 1 hyperplane. Looking at this image intuitively, we see it can be divided into 2 parts by 1 straight line. So SVM classification on **linear** data for a dataset of 2 classes, for example here we have 2</code>                                                        | <code>in the left figure here we see two sets, blue and orange, and it is impossible to separate them with a single straight line. For example, if we draw a line like this or a line like that, there is no way to divide it into two parts with a single straight line; we can only have a very complex curve like this that weaves through to separate it into two parts. This is called an example of data classification that is non-linear. Above here is a straight line, so this is linear, and a straight line cannot separate this dataset into</code>                                                                                                                                             |
  | <code>Which actions in a game can directly affect the score we achieve?</code>                                     | <code>arm down or hold it still, so this is 1 arm joint, and the reward is plus 1 for each moment it stands upright and does not fall. In Atari games, the goal is to complete the game with the highest possible score, our state S is the raw pixel data of the game state, and our actions are the game controls, such as moving left, right, up, or down, and our reward is the score increase or decrease at each time step. Subscribe to the Ghien Mi Go channel so you do not miss interesting videos</code>                                                                                                                                                                                         | <code>. These are several types of problems that use reinforcement learning. For example, in the diagram here we see playing a game: our state is the position of the pieces on each square, our action is which piece we move next, and our reward is the feedback from the environment—what reward we get for taking that action. That is chess. In robot control, we specify what the robot must do next to achieve its goal; for example, in the example here we see we must control the movements of the arm</code>                                                                                                                                                                                    | <code>. an action in that state helps the Agent not only look at short-term rewards, because in many situations and problems, if we only rely on short-term actions, the long-term outcome can be very bad, especially in chess, right? For example, our opponent might bait us into capturing a piece, and after we capture it we might get checkmated. Therefore, long-term reward is a very important expectation that we need to estimate to make optimal actions. Its characteristic is the value of the state. The value of a state is</code>                                                                                                                                                            | <code>whether to brake the car or not. For example, in Mario we have discrete actions: moving left, moving right, or jumping. In a self-driving car in a real environment, our actions are continuous values, such as our speed or how hard we press the gas or brake pedal; or discrete actions, such as deciding whether to accelerate or decelerate, turn left or turn right. Along with these discrete actions come continuous actions, such as how much to accelerate, how much gas to apply, and how much to turn</code>                                                                                                                                                                                  | <code>with the goal of balancing a pole on this cart, we have states S that tell us what angle theta the pole currently makes with the vertical axis. The goal is for theta to be 0 so the pole stands straight up. Angular velocity, horizontal position x, and horizontal velocity are the state of the pole. Our action is the horizontal force applied to the cart—that is action A (note that we misspoke earlier, this is action A). And what is the reward? Plus 1 at each time step that the pole remains upright, meaning if the pole reaches the state</code>                                                                                                                                       | <code>and we have to wait some time before it can give a reward. These are 2 different types of reward: immediate or delayed. Delayed reward is probably the most common because for a current action, we often cannot see the reward immediately and must wait many steps later to clearly see the returned reward. For example, if our reward is winning the entire chess game, it takes many steps to see this reward; if we win the game, our score is clearly very high, plus 100 points. If a robot collides with an obstacle, that results in a negative reward of</code>                                                                                                                          |
  | <code>How do we use drop_duplicates in pandas to effectively remove duplicate records?</code>                        | <code>. Then drop_duplicates. That means in our table, when two rows of data have the same values, it removes one and leaves only a single row. Besides that, there are many other functions, such as df.head(), which takes the first N rows, or df.tail(), which takes the last N rows. Then operations on columns. For example, this is the function, this is the method for selecting columns. For example, in this table there are many columns, but now we want to filter out the blue columns like this, so we specify the column names we want to retrieve, such as the Width, Height, and Species columns</code>                                                                                   | <code>data consistency properties, then we can remove duplicate data—if our data has too many duplicates, it also affects the performance of the machine learning model, and we use drop_duplicates to remove those duplicate records. Then we remove unnecessary data columns. For example, there are columns we know in advance are not related to making the final output prediction, such as an index column or an employee ID column; these are usually random values and do not contribute much to training, so</code>                                                                                                                                                                                    | <code>. For example, we see a whole table like this and df['Length'] greater than 7. That means extracting the rows that satisfy the condition that the value of some column, for example this Length column, is greater than 7. So among the values in this Length column, any value greater than 7 is retrieved. For example, here there are two rows with values greater than 7, so it picks two rows. It creates a new table containing two observations whose Length field is greater than 7. Then drop_duplicates</code>                                                                                                                                                                                  | <code>. This is the loss function for a single data sample. In this pseudocode, we iterate over every epoch and for each epoch we shuffle our data. That means the data is shuffled, so here it is not data but shuffle data. After that, for each example, we take exactly one sample at random. Then we compute the loss, compute the gradient, and update the parameters. Each pass through this is one data sample. Each example is one data sample</code>                                                                                                                                                                                                                                             | <code>or not, that is understanding our data—the questions we need to answer. The next step is the prerequisite for cleaning data later, because when we analyze the data it identifies problems that still exist in our data: for example, missing data where some attribute fields contain empty or undefined values, or duplicate data where two rows are identical. When two rows are identical, it causes our data to be redundant, and if this duplicate data situation is too</code>                                                                                                                                                                                                                       | <code>. And our pseudocode will be mini-batch GD: we loop over the number of epochs and for each iteration, each epoch, we shuffle the data, randomize the data. So this is shuffle data. Then after we shuffle the data, we take a batch using a get_batch function. This get_batch function splits our data into multiple parts. For example, each of these parts is a batch. We iterate through all batches in this shuffle data. We start by training on this data, then we train on the next data, the next batch. Then we train on the next part</code>                                                                                                                                                   |
* Loss: [<code>CachedMultipleNegativesRankingLoss</code>](https://sbert.net/docs/package_reference/sentence_transformer/losses.html#cachedmultiplenegativesrankingloss) with these parameters:
  ```json
  {
      "scale": 20.0,
      "similarity_fct": "cos_sim",
      "mini_batch_size": 8,
      "gather_across_devices": false
  }
  ```

### Training Hyperparameters
#### Non-Default Hyperparameters

- `per_device_train_batch_size`: 64
- `per_device_eval_batch_size`: 64
- `fp16`: True
- `multi_dataset_batch_sampler`: round_robin

#### All Hyperparameters
<details><summary>Click to expand</summary>

- `overwrite_output_dir`: False
- `do_predict`: False
- `eval_strategy`: no
- `prediction_loss_only`: True
- `per_device_train_batch_size`: 64
- `per_device_eval_batch_size`: 64
- `per_gpu_train_batch_size`: None
- `per_gpu_eval_batch_size`: None
- `gradient_accumulation_steps`: 1
- `eval_accumulation_steps`: None
- `torch_empty_cache_steps`: None
- `learning_rate`: 5e-05
- `weight_decay`: 0.0
- `adam_beta1`: 0.9
- `adam_beta2`: 0.999
- `adam_epsilon`: 1e-08
- `max_grad_norm`: 1
- `num_train_epochs`: 3
- `max_steps`: -1
- `lr_scheduler_type`: linear
- `lr_scheduler_kwargs`: {}
- `warmup_ratio`: 0.0
- `warmup_steps`: 0
- `log_level`: passive
- `log_level_replica`: warning
- `log_on_each_node`: True
- `logging_nan_inf_filter`: True
- `save_safetensors`: True
- `save_on_each_node`: False
- `save_only_model`: False
- `restore_callback_states_from_checkpoint`: False
- `no_cuda`: False
- `use_cpu`: False
- `use_mps_device`: False
- `seed`: 42
- `data_seed`: None
- `jit_mode_eval`: False
- `bf16`: False
- `fp16`: True
- `fp16_opt_level`: O1
- `half_precision_backend`: auto
- `bf16_full_eval`: False
- `fp16_full_eval`: False
- `tf32`: None
- `local_rank`: 0
- `ddp_backend`: None
- `tpu_num_cores`: None
- `tpu_metrics_debug`: False
- `debug`: []
- `dataloader_drop_last`: False
- `dataloader_num_workers`: 0
- `dataloader_prefetch_factor`: None
- `past_index`: -1
- `disable_tqdm`: False
- `remove_unused_columns`: True
- `label_names`: None
- `load_best_model_at_end`: False
- `ignore_data_skip`: False
- `fsdp`: []
- `fsdp_min_num_params`: 0
- `fsdp_config`: {'min_num_params': 0, 'xla': False, 'xla_fsdp_v2': False, 'xla_fsdp_grad_ckpt': False}
- `fsdp_transformer_layer_cls_to_wrap`: None
- `accelerator_config`: {'split_batches': False, 'dispatch_batches': None, 'even_batches': True, 'use_seedable_sampler': True, 'non_blocking': False, 'gradient_accumulation_kwargs': None}
- `parallelism_config`: None
- `deepspeed`: None
- `label_smoothing_factor`: 0.0
- `optim`: adamw_torch_fused
- `optim_args`: None
- `adafactor`: False
- `group_by_length`: False
- `length_column_name`: length
- `project`: huggingface
- `trackio_space_id`: trackio
- `ddp_find_unused_parameters`: None
- `ddp_bucket_cap_mb`: None
- `ddp_broadcast_buffers`: False
- `dataloader_pin_memory`: True
- `dataloader_persistent_workers`: False
- `skip_memory_metrics`: True
- `use_legacy_prediction_loop`: False
- `push_to_hub`: False
- `resume_from_checkpoint`: None
- `hub_model_id`: None
- `hub_strategy`: every_save
- `hub_private_repo`: None
- `hub_always_push`: False
- `hub_revision`: None
- `gradient_checkpointing`: False
- `gradient_checkpointing_kwargs`: None
- `include_inputs_for_metrics`: False
- `include_for_metrics`: []
- `eval_do_concat_batches`: True
- `fp16_backend`: auto
- `push_to_hub_model_id`: None
- `push_to_hub_organization`: None
- `mp_parameters`: 
- `auto_find_batch_size`: False
- `full_determinism`: False
- `torchdynamo`: None
- `ray_scope`: last
- `ddp_timeout`: 1800
- `torch_compile`: False
- `torch_compile_backend`: None
- `torch_compile_mode`: None
- `include_tokens_per_second`: False
- `include_num_input_tokens_seen`: no
- `neftune_noise_alpha`: None
- `optim_target_modules`: None
- `batch_eval_metrics`: False
- `eval_on_start`: False
- `use_liger_kernel`: False
- `liger_kernel_config`: None
- `eval_use_gather_object`: False
- `average_tokens_across_devices`: True
- `prompts`: None
- `batch_sampler`: batch_sampler
- `multi_dataset_batch_sampler`: round_robin
- `router_mapping`: {}
- `learning_rate_mapping`: {}

</details>

### Training Logs
| Epoch  | Step | Training Loss |
|:------:|:----:|:-------------:|
| 1.2690 | 500  | 1.7203        |
| 2.5381 | 1000 | 1.117         |


### Framework Versions
- Python: 3.12.9
- Sentence Transformers: 5.1.2
- Transformers: 4.57.1
- PyTorch: 2.10.0+cu128
- Accelerate: 1.10.1
- Datasets: 4.3.0
- Tokenizers: 0.22.1

## Citation

### BibTeX

#### Sentence Transformers
```bibtex
@inproceedings{reimers-2019-sentence-bert,
    title = "Sentence-BERT: Sentence Embeddings using Siamese BERT-Networks",
    author = "Reimers, Nils and Gurevych, Iryna",
    booktitle = "Proceedings of the 2019 Conference on Empirical Methods in Natural Language Processing",
    month = "11",
    year = "2019",
    publisher = "Association for Computational Linguistics",
    url = "https://arxiv.org/abs/1908.10084",
}
```

#### CachedMultipleNegativesRankingLoss
```bibtex
@misc{gao2021scaling,
    title={Scaling Deep Contrastive Learning Batch Size under Memory Limited Setup},
    author={Luyu Gao and Yunyi Zhang and Jiawei Han and Jamie Callan},
    year={2021},
    eprint={2101.06983},
    archivePrefix={arXiv},
    primaryClass={cs.LG}
}
```

<!--
## Glossary

*Clearly define terms in order to be accessible across audiences.*
-->

<!--
## Model Card Authors

*Lists the people who create the model card, providing recognition and accountability for the detailed work that goes into its construction.*
-->

<!--
## Model Card Contact

*Provides a way for people who have updates to the Model Card, suggestions, or questions, to contact the Model Card authors.*
-->